"""
Fingerprint storage and retrieval.

Ports ``matlab_reference/build_database.m``. MATLAB used a ``containers.Map``
from hash-as-string to an Nx2 [track_id, time] list, held entirely in memory
and saved as a .mat. That works for 13 tracks and stops working shortly after.

SCHEMA DESIGN -- WHY IT LOOKS LIKE THIS
----------------------------------------
SQLite now, Postgres later, without a rewrite. The concrete choices that buy
that portability:

* No SQLite-only syntax (no AUTOINCREMENT, no rowid tricks, no INSERT OR
  REPLACE). Everything here is ordinary SQL that Postgres also accepts.
* ``fingerprints.hash`` is a plain signed INTEGER holding a uint32 value.
  SQLite integers are 64-bit so a uint32 always fits without sign games, and
  Postgres BIGINT behaves identically. Storing it as TEXT -- the direct
  translation of MATLAB's ``num2str(hash)`` map key -- would have been the
  literal port and would have cost roughly 4x the space and a much slower
  index. This is a deliberate divergence from the reference in representation
  only: the hash *values* are unchanged, so parity is unaffected.
* The hot path is a single equality join on ``fingerprints.hash``, which is the
  one access pattern that has to be fast. The covering index on
  (hash, track_id, offset_frame) lets the lookup be answered from the index
  alone.
* Track metadata is kept in a separate table from fingerprints so the ingest
  pipeline can record provenance/licence per track without touching the hot
  table, and so a track can be re-fingerprinted without losing its provenance.

WHAT IS AND IS NOT SAFE TO SHIP
-------------------------------
This database contains only derived data: 30-bit integers and frame offsets.
It is not the audio and cannot be inverted back into audio. It is therefore
fine to commit and deploy -- unlike the files in data/, which never leave the
machine. The API layer must never join a match back to an audio path for the
client; see api/ for how that is enforced.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .params import Params

SCHEMA = """
CREATE TABLE IF NOT EXISTS tracks (
    id            INTEGER PRIMARY KEY,
    title         TEXT    NOT NULL,
    artist        TEXT    NOT NULL,
    -- Local filename, kept for rebuilds and for the parity harness only.
    -- NEVER returned by the API: it is the one field that could point a client
    -- at an audio file.
    filename      TEXT    NOT NULL,
    duration_s    REAL,
    -- From the file's tags, for personal-library builds. NULL for the ingest
    -- corpus, whose catalogues have no album concept worth keeping.
    album         TEXT,
    track_no      INTEGER,
    -- Provenance, populated by the ingest pipeline. NULL for the original 13
    -- class tracks, which are deliberately not redistributable and exist only
    -- in the offline validation corpus.
    source_url    TEXT,
    license       TEXT,
    license_url   TEXT,
    attribution   TEXT,
    checksum      TEXT,
    added_at      TEXT,
    -- Which corpus this row belongs to: 'original_13' (validation only, never
    -- served) or 'expanded' (the public demo database).
    corpus        TEXT    NOT NULL DEFAULT 'expanded',
    n_hashes      INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS fingerprints (
    hash          INTEGER NOT NULL,
    track_id      INTEGER NOT NULL,
    offset_frame  INTEGER NOT NULL
);

-- The only index that matters for query latency. Covering: the lookup never
-- has to touch the table heap.
CREATE INDEX IF NOT EXISTS idx_fp_hash
    ON fingerprints (hash, track_id, offset_frame);

-- Records the parameters the database was built with. A database built with
-- different params is not searchable by a differently-configured client -- the
-- hashes simply will not line up -- so this is checked at open time rather
-- than silently returning zero matches.
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


@dataclass
class TrackRecord:
    """One row of ``tracks``, as returned to callers."""

    id: int
    title: str
    artist: str
    duration_s: float | None = None
    album: str | None = None
    track_no: int | None = None
    source_url: str | None = None
    license: str | None = None
    license_url: str | None = None
    attribution: str | None = None
    corpus: str = "expanded"
    n_hashes: int = 0


def connect(path: str | Path) -> sqlite3.Connection:
    """Open (creating if needed) a fingerprint database."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    # WAL lets the API read while an ingest run writes. Harmless on a fresh DB.
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.executescript(SCHEMA)
    _migrate(conn)
    return conn


# Columns added after databases already existed. CREATE TABLE IF NOT EXISTS
# leaves an old table alone, so they are added here instead. Purely additive and
# nullable, so an old database stays valid and no hash has to be recomputed.
_ADDED_COLUMNS = {"album": "TEXT", "track_no": "INTEGER"}


def _migrate(conn: sqlite3.Connection) -> None:
    have = {r["name"] for r in conn.execute("PRAGMA table_info(tracks)")}
    for col, typ in _ADDED_COLUMNS.items():
        if col not in have:
            conn.execute(f"ALTER TABLE tracks ADD COLUMN {col} {typ}")
    conn.commit()


def params_signature(params: Params) -> str:
    """
    Stable string identifying the parameter set a database was built with.

    Only the parameters that affect hash values are included -- match_threshold
    and the evaluation settings are query-time knobs and can be retuned without
    invalidating stored hashes, which is exactly what Phase 4 needs to do.
    """
    fields = [
        "target_fs", "window_size", "overlap_ratio", "freq_range",
        "peak_neighborhood", "peak_threshold_dB", "max_peaks_per_frame",
        "target_zone_t", "target_zone_f", "fan_out", "freq_bits", "dt_bits",
    ]
    return ";".join(f"{f}={getattr(params, f)}" for f in fields)


def set_params_signature(conn: sqlite3.Connection, params: Params) -> None:
    conn.execute(
        "INSERT INTO meta (key, value) VALUES ('params_signature', ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (params_signature(params),),
    )
    conn.commit()


def check_params_signature(conn: sqlite3.Connection, params: Params) -> None:
    """Raise if the database was built with hash-affecting params that differ."""
    row = conn.execute(
        "SELECT value FROM meta WHERE key='params_signature'"
    ).fetchone()
    if row is None:
        return  # empty/new database
    if row["value"] != params_signature(params):
        raise ValueError(
            "Database was built with different hash-affecting parameters.\n"
            f"  database: {row['value']}\n"
            f"  current : {params_signature(params)}\n"
            "Rebuild the database, or restore the parameters it was built with."
        )


def add_track(
    conn: sqlite3.Connection,
    *,
    title: str,
    artist: str,
    filename: str,
    duration_s: float | None = None,
    source_url: str | None = None,
    license: str | None = None,
    license_url: str | None = None,
    attribution: str | None = None,
    checksum: str | None = None,
    added_at: str | None = None,
    corpus: str = "expanded",
    album: str | None = None,
    track_no: int | None = None,
) -> int:
    cur = conn.execute(
        "INSERT INTO tracks (title, artist, filename, duration_s, source_url,"
        " license, license_url, attribution, checksum, added_at, corpus,"
        " album, track_no)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (title, artist, filename, duration_s, source_url, license, license_url,
         attribution, checksum, added_at, corpus, album, track_no),
    )
    return int(cur.lastrowid)


def insert_fingerprints(
    conn: sqlite3.Connection,
    track_id: int,
    hashes: np.ndarray,
    hash_times: np.ndarray,
) -> int:
    """Bulk-insert one track's hashes. Caller commits."""
    # strict=True: hashes and hash_times are produced together and must stay
    # the same length. Silent truncation here would corrupt a track's index.
    rows = zip(
        (int(h) for h in hashes),
        (track_id for _ in range(len(hashes))),
        (int(t) for t in hash_times),
        strict=True,
    )
    conn.executemany(
        "INSERT INTO fingerprints (hash, track_id, offset_frame) VALUES (?,?,?)",
        rows,
    )
    conn.execute(
        "UPDATE tracks SET n_hashes = n_hashes + ? WHERE id = ?",
        (int(len(hashes)), track_id),
    )
    return int(len(hashes))


def lookup(conn: sqlite3.Connection, hashes: np.ndarray) -> np.ndarray:
    """
    Look up every query hash at once.

    Returns an (M, 3) int64 array of [query_index, track_id, offset_frame], one
    row per (query hash occurrence, database occurrence) pair -- the same
    (t_database, t_sample) pairing MATLAB accumulated into ``time_pairs``.

    Implemented as a join against a temporary table rather than a Python loop
    of point lookups. A 15-second query produces roughly 1500 hashes; that is
    1500 round trips through the sqlite3 layer if done naively, versus one
    indexed join here.
    """
    if len(hashes) == 0:
        return np.zeros((0, 3), dtype=np.int64)

    conn.execute("DROP TABLE IF EXISTS _q")
    conn.execute("CREATE TEMP TABLE _q (qi INTEGER, hash INTEGER)")
    conn.executemany(
        "INSERT INTO _q (qi, hash) VALUES (?,?)",
        ((i, int(h)) for i, h in enumerate(hashes)),
    )
    conn.execute("CREATE INDEX _q_hash ON _q (hash)")
    rows = conn.execute(
        "SELECT _q.qi, f.track_id, f.offset_frame "
        "FROM _q JOIN fingerprints f ON f.hash = _q.hash"
    ).fetchall()
    conn.execute("DROP TABLE IF EXISTS _q")

    if not rows:
        return np.zeros((0, 3), dtype=np.int64)
    return np.asarray(rows, dtype=np.int64)


def get_tracks(conn: sqlite3.Connection, corpus: str | None = None) -> list[TrackRecord]:
    sql = ("SELECT id, title, artist, duration_s, album, track_no, source_url,"
           " license, license_url, attribution, corpus, n_hashes FROM tracks")
    args: tuple = ()
    if corpus is not None:
        sql += " WHERE corpus = ?"
        args = (corpus,)
    sql += " ORDER BY id"
    return [TrackRecord(**dict(r)) for r in conn.execute(sql, args).fetchall()]


def stats(conn: sqlite3.Connection) -> dict:
    n_tracks = conn.execute("SELECT COUNT(*) c FROM tracks").fetchone()["c"]
    n_fp = conn.execute("SELECT COUNT(*) c FROM fingerprints").fetchone()["c"]
    n_uniq = conn.execute(
        "SELECT COUNT(*) c FROM (SELECT DISTINCT hash FROM fingerprints)"
    ).fetchone()["c"]
    return {"n_tracks": n_tracks, "total_hashes": n_fp, "unique_hashes": n_uniq}


def get_track_files(conn: sqlite3.Connection) -> dict[str, int]:
    """
    Map local filename -> track_id.

    OFFLINE USE ONLY -- the parity harness and the ingest de-duplicator need to
    tie a row back to a file on disk. This is deliberately NOT part of
    ``TrackRecord`` / ``get_tracks``, because those feed the API response and
    the filename is the one column that could point a client at audio. Keeping
    it behind a separate function means a leak would have to be an explicit
    call, not an accidental field.
    """
    return {r["filename"]: int(r["id"])
            for r in conn.execute("SELECT id, filename FROM tracks")}
