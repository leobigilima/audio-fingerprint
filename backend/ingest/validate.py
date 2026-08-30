"""
Validation of incoming audio, before it is allowed into the corpus.

Every check here answers a specific way an ingest run can quietly produce a
broken database. They run in cheapest-first order, so an obviously bad file is
rejected before anything expensive touches it.

  1. decodable       -- the file is what it claims to be
  2. duration        -- long enough to fingerprint, short enough to be a track
  3. not silent      -- a decodable file of digital silence yields no peaks
  4. checksum unique -- byte-identical re-download of something already held
  5. fingerprint unique -- the SAME RECORDING under a different filename,
                        different encoder, or a different catalogue entry

Check 5 is the one that needs a real algorithm, and this project happens to
have one lying around.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import numpy as np

from ..fingerprint import (
    DEFAULT, Params, compute_spectrogram, find_peaks_constellation,
    generate_fingerprints, load_audio, probe,
)

MIN_DURATION_S = 30.0
MAX_DURATION_S = 900.0
MIN_RMS = 1e-4
# Fraction of a new track's hashes that must collide with an existing track,
# at a consistent time alignment, before it is called a duplicate.
DUPLICATE_HASH_FRACTION = 0.20


@dataclass
class ValidationResult:
    ok: bool
    reason: str = ""
    detail: str = ""
    duration_s: float = 0.0
    samplerate: int = 0
    channels: int = 0
    format: str = ""
    n_peaks: int = 0
    n_hashes: int = 0
    duplicate_of: Optional[str] = None


def validate_file(
    path: Path, conn: Optional[sqlite3.Connection] = None, params: Params = DEFAULT
) -> ValidationResult:
    """Run every check against one downloaded file."""
    path = Path(path)

    # 1. Decodable, and readable as the format its extension claims.
    try:
        info = probe(path)
    except Exception as exc:
        return ValidationResult(False, "undecodable", str(exc))

    dur = float(info["duration_s"])
    base = dict(duration_s=round(dur, 2), samplerate=int(info["samplerate"]),
                channels=int(info["channels"]), format=str(info["format"]))

    # 2. Duration. Too short and there is not enough material for the target
    #    zone to span; too long and it is probably a DJ set or a podcast, not
    #    the kind of track this demo is about.
    if dur < MIN_DURATION_S:
        return ValidationResult(False, "too_short",
                                f"{dur:.1f}s < {MIN_DURATION_S}s", **base)
    if dur > MAX_DURATION_S:
        return ValidationResult(False, "too_long",
                                f"{dur:.1f}s > {MAX_DURATION_S}s", **base)

    # 3. Actually decode. probe() only reads the header, so a file can pass
    #    step 1 and still fail here on truncated or corrupt frame data.
    try:
        audio, fs = load_audio(path, params)
    except Exception as exc:
        return ValidationResult(False, "decode_failed", str(exc), **base)

    rms = float(np.sqrt(np.mean(audio**2))) if audio.size else 0.0
    if rms < MIN_RMS:
        return ValidationResult(False, "silent",
                                f"RMS {rms:.2e} < {MIN_RMS:.0e}", **base)

    # 4. Fingerprint it -- needed for the duplicate check, and reused by the
    #    caller so the audio is never processed twice.
    S, _f, _t = compute_spectrogram(audio, fs, params)
    pf, pt = find_peaks_constellation(S, params)
    hashes, times = generate_fingerprints(pf, pt, params)
    base.update(n_peaks=int(len(pf)), n_hashes=int(len(hashes)))

    if len(hashes) == 0:
        return ValidationResult(False, "no_hashes",
                                "Decodes and is not silent, but produced no "
                                "fingerprints -- likely near-constant spectral "
                                "content (a drone or a test tone).", **base)

    # 5. Fingerprint-level duplicate detection.
    if conn is not None:
        dup = find_duplicate(conn, hashes, times, params)
        if dup:
            name, frac = dup
            return ValidationResult(
                False, "duplicate_fingerprint",
                f"{frac:.0%} of hashes align with an existing track", **base,
                duplicate_of=name,
            )

    return ValidationResult(True, **base)


def find_duplicate(
    conn: sqlite3.Connection, hashes: np.ndarray, times: np.ndarray,
    params: Params = DEFAULT,
) -> Optional[tuple[str, float]]:
    """
    Detect a track already in the database, by fingerprint rather than by bytes.

    A checksum catches a byte-identical re-download and nothing else. The real
    problem is the SAME RECORDING arriving as a different file: a different
    bitrate, a different catalogue's copy, a remaster, the same upload
    mirrored under a new title. Those have different checksums and identical
    music, and letting them in corrupts the demo -- two entries compete for
    every query, splitting the score and making both look uncertain.

    Reuses the matcher's own alignment logic: a genuine duplicate does not just
    share hashes, it shares them at ONE consistent time offset. Requiring
    alignment rather than raw collision count is what keeps two different tracks
    that merely share a drum loop from being called duplicates.
    """
    from ..fingerprint import database as db
    from ..fingerprint.matcher import score_alignments

    pairs = db.lookup(conn, hashes)
    if pairs.shape[0] == 0:
        return None

    scored = score_alignments(pairs, times, params)
    if not scored:
        return None

    track_id, (score, _offset, _raw) = max(scored.items(), key=lambda kv: kv[1][0])
    frac = score / max(len(hashes), 1)
    if frac < DUPLICATE_HASH_FRACTION:
        return None

    row = conn.execute(
        "SELECT title, artist FROM tracks WHERE id = ?", (track_id,)
    ).fetchone()
    name = f"{row['artist']} - {row['title']}" if row else f"track_id={track_id}"
    return name, frac
