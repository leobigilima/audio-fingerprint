"""
FastAPI service exposing the fingerprinting pipeline.

DESIGN CONSTRAINT THAT SHAPES THIS WHOLE MODULE
------------------------------------------------
A successful identification returns METADATA ONLY: title, artist, matched
offset, confidence, and the licence/attribution the track was ingested under.
It never returns audio bytes, and never returns anything a client could use to
locate audio on this server.

That is enforced structurally rather than by remembering to be careful:

  * ``TrackScore`` and ``TrackRecord`` -- the objects that reach a response --
    have no ``filename`` field at all. The column exists in the database but is
    reachable only via ``database.get_track_files()``, an explicitly
    offline-only accessor. A leak would require someone to add a new field and
    a new call, not to forget to strip one.
  * Every query is scoped to one corpus -- ``expanded`` by default, or
    ``library`` when started with ``FINGERPRINT_CORPUS=library``. The original
    13 class tracks are tagged ``original_13``, which is refused as a served
    corpus, so they are unreachable through the API even when corpora share a
    database file.
  * There is no static-file mount and no route that takes a path.

The "listen to this" affordance in the UI is a search link out to an external
service, built from title and artist. This app is not a music host.
"""

from __future__ import annotations

import io
import os
import sqlite3
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import numpy as np
import soundfile as sf
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fingerprint import DEPLOY, identify  # noqa: E402
from fingerprint import database as db

# --- Limits ---------------------------------------------------------------
# A microphone query is a short clip. These caps exist so a malformed or
# hostile upload cannot turn into an unbounded decode.
MAX_UPLOAD_BYTES = 12 * 1024 * 1024   # 12 MB
MAX_DURATION_S = 30.0                 # anything longer is not a "snippet"
MIN_DURATION_S = 0.5                  # below this there are too few frames

DB_PATH = Path(os.environ.get("FINGERPRINT_DB", "data/fingerprints.sqlite"))
# 'library' is for running the demo against your own music on your own machine
# (see build_db). 'original_13' is deliberately not accepted: the parity corpus
# must stay unreachable through the API however the server is started.
SERVABLE_CORPORA = ("expanded", "library")
SERVED_CORPUS = os.environ.get("FINGERPRINT_CORPUS", "expanded")
if SERVED_CORPUS not in SERVABLE_CORPORA:
    raise RuntimeError(
        f"FINGERPRINT_CORPUS={SERVED_CORPUS!r} is not servable; "
        f"choose one of {SERVABLE_CORPORA}."
    )

app = FastAPI(
    title="Audio Fingerprinting API",
    description=(
        "Shazam-style audio identification. Python port of a MATLAB system "
        "built for EE 30025 at Notre Dame, following Wang (2003). "
        "Identification returns metadata only -- never audio."
    ),
    version="0.3.0",
)

# The frontend is served from a different origin in development. Tightened to
# an explicit allowlist rather than "*" so a deployed instance is not a free
# identification API for arbitrary pages.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        o.strip() for o in os.environ.get(
            "CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
        ).split(",") if o.strip()
    ],
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


@contextmanager
def get_db() -> Iterator[sqlite3.Connection]:
    """
    One SQLite connection per request.

    SQLite connections are not safe to share across threads, and FastAPI runs
    sync endpoints in a threadpool. Opening per request is cheap (SQLite has no
    handshake) and avoids both a global lock and check_same_thread footguns.
    Under WAL, concurrent readers do not block each other.
    """
    if not DB_PATH.exists():
        raise HTTPException(
            503,
            f"Fingerprint database not found at {DB_PATH}. "
            "Build it with: python -m backend.build_db",
        )
    conn = db.connect(DB_PATH)
    try:
        yield conn
    finally:
        conn.close()


# --- Response models -------------------------------------------------------

class Attribution(BaseModel):
    """
    Licence information for a matched track.

    Returned on every successful match, not as an optional extra. Most
    Creative Commons licences require attribution at the point of use, so the
    client needs this to display a compliant credit -- shipping it by default
    is what makes the demo licence-correct rather than licence-hopeful.
    """
    license: str | None = None
    license_url: str | None = None
    attribution: str | None = None
    source_url: str | None = None


class Candidate(BaseModel):
    title: str
    artist: str
    score: int = Field(description="Time-aligned matching hashes (histogram peak).")
    offset_s: float = Field(description="Where in the track the query starts.")
    raw_matches: int = Field(description="Total hash collisions, aligned or not.")


class IdentifyResponse(BaseModel):
    matched: bool
    title: str | None = None
    artist: str | None = None
    offset_s: float | None = Field(
        None, description="Matched position within the track, in seconds."
    )
    score: int | None = None
    confidence: float | None = Field(
        None, description="0-1 heuristic. See the note in the source; not a probability."
    )
    threshold: int
    query_hashes: int
    query_duration_s: float
    elapsed_ms: int
    attribution: Attribution | None = None
    search_url: str | None = Field(
        None,
        description="External search link. This API never serves audio itself.",
    )
    runners_up: list[Candidate] = Field(default_factory=list)


class TrackOut(BaseModel):
    id: int
    title: str
    artist: str
    duration_s: float | None = None
    album: str | None = None
    track_no: int | None = None
    license: str | None = None
    license_url: str | None = None
    attribution: str | None = None
    source_url: str | None = None
    n_hashes: int


# --- Helpers ---------------------------------------------------------------

def _confidence(score: int, runner_up: int, threshold: int) -> float:
    """
    Map a raw score to a 0-1 display value.

    This is a PRESENTATION heuristic, not a calibrated probability, and it is
    labelled as such in the response model. It combines two signals that fail
    in different ways:

      * absolute score vs threshold -- saturates, since a score of 200 is not
        meaningfully more certain than 100;
      * the gap to the runner-up -- the more stable discriminator as the
        database grows, because coincidental collisions rise for every track
        at once while the true alignment spike does not.

    Calibrating this against measured false-accept rates is Phase 4 work. Until
    that measurement exists, this deliberately stays a documented heuristic
    rather than a number dressed up as a probability.
    """
    abs_part = min(1.0, score / (threshold * 8.0))
    rel_part = 1.0 - (runner_up / score) if score > 0 else 0.0
    return round(max(0.0, min(1.0, 0.5 * abs_part + 0.5 * rel_part)), 3)


def _search_url(title: str, artist: str) -> str:
    """A link out, so the UI can offer 'listen' without this app hosting audio."""
    from urllib.parse import quote_plus
    return f"https://duckduckgo.com/?q={quote_plus(f'{artist} {title}')}"


def _decode_upload(raw: bytes, filename: str) -> tuple[np.ndarray, int]:
    """
    Decode an uploaded clip to a mono float array.

    Accepts anything libsndfile handles (WAV, FLAC, OGG, AIFF, MP3, ...).
    Notably that does NOT include WebM/Opus, which is what a browser's
    MediaRecorder produces by default -- so the frontend encodes 8 kHz mono WAV
    from the Web Audio API instead of uploading a MediaRecorder blob. That
    choice avoids a server-side ffmpeg dependency entirely and makes the upload
    about 20x smaller than 44.1 kHz stereo.
    """
    try:
        audio, fs = sf.read(io.BytesIO(raw), dtype="float64", always_2d=True)
    except Exception as exc:
        raise HTTPException(
            415,
            f"Could not decode '{filename}'. Supported: WAV, FLAC, OGG, AIFF, MP3. "
            "WebM/Opus is not supported -- send WAV. "
            f"(decoder said: {exc})",
        ) from exc
    if audio.size == 0:
        raise HTTPException(400, "Uploaded audio is empty.")
    return audio.mean(axis=1), int(fs)


# --- Routes ----------------------------------------------------------------

@app.get("/health")
def health() -> dict:
    ok = DB_PATH.exists()
    out: dict = {"status": "ok" if ok else "no_database", "database": str(DB_PATH)}
    if ok:
        with get_db() as conn:
            st = db.stats(conn)
            n_served = len(db.get_tracks(conn, corpus=SERVED_CORPUS))
        out.update(st)
        out["served_tracks"] = n_served
        out["served_corpus"] = SERVED_CORPUS
    return out


@app.get("/tracks", response_model=list[TrackOut])
def list_tracks() -> list[TrackOut]:
    """
    The searchable catalogue, with licence and attribution for each track.

    Scoped to the served corpus, so the non-redistributable original 13 never
    appear here even if they share the database file.
    """
    with get_db() as conn:
        return [
            TrackOut(
                id=t.id, title=t.title, artist=t.artist, duration_s=t.duration_s,
                album=t.album, track_no=t.track_no, license=t.license, license_url=t.license_url,
                attribution=t.attribution, source_url=t.source_url,
                n_hashes=t.n_hashes,
            )
            for t in db.get_tracks(conn, corpus=SERVED_CORPUS)
        ]


@app.post("/identify", response_model=IdentifyResponse)
async def identify_clip(file: UploadFile = File(...)) -> IdentifyResponse:
    """
    Identify an uploaded audio snippet.

    Returns metadata only. See the module docstring for why that is a
    structural property of this service rather than a convention.
    """
    raw = await file.read()
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            413, f"Upload too large ({len(raw)} bytes); limit is {MAX_UPLOAD_BYTES}."
        )
    if not raw:
        raise HTTPException(400, "Empty upload.")

    audio, fs = _decode_upload(raw, file.filename or "clip")
    duration = len(audio) / fs
    if duration > MAX_DURATION_S:
        raise HTTPException(
            413, f"Clip is {duration:.1f}s; limit is {MAX_DURATION_S:.0f}s."
        )
    if duration < MIN_DURATION_S:
        raise HTTPException(
            400,
            f"Clip is {duration:.2f}s -- too short to fingerprint "
            f"(minimum {MIN_DURATION_S}s).",
        )

    t0 = time.perf_counter()
    with get_db() as conn:
        # DEPLOY, not DEFAULT: the live threshold is the measured one.
        # See params.py for the measurement behind the difference.
        result = identify(conn, audio, fs, DEPLOY, corpus=SERVED_CORPUS)
        meta = {t.id: t for t in db.get_tracks(conn, corpus=SERVED_CORPUS)}
    elapsed_ms = int((time.perf_counter() - t0) * 1000)

    runners = [
        Candidate(title=r.title, artist=r.artist, score=r.score,
                  offset_s=round(r.offset_s, 2), raw_matches=r.raw_matches)
        for r in result.ranked[1:4]
    ]

    if not result.matched or result.best is None:
        return IdentifyResponse(
            matched=False, threshold=result.threshold,
            query_hashes=result.query_hashes,
            query_duration_s=round(duration, 2),
            elapsed_ms=elapsed_ms, runners_up=runners,
        )

    best = result.best
    runner_up = result.ranked[1].score if len(result.ranked) > 1 else 0
    tm = meta.get(best.track_id)

    return IdentifyResponse(
        matched=True,
        title=best.title,
        artist=best.artist,
        offset_s=round(best.offset_s, 2),
        score=best.score,
        confidence=_confidence(best.score, runner_up, result.threshold),
        threshold=result.threshold,
        query_hashes=result.query_hashes,
        query_duration_s=round(duration, 2),
        elapsed_ms=elapsed_ms,
        attribution=Attribution(
            license=tm.license if tm else None,
            license_url=tm.license_url if tm else None,
            attribution=tm.attribution if tm else None,
            source_url=tm.source_url if tm else None,
        ),
        search_url=_search_url(best.title, best.artist),
        runners_up=runners,
    )
