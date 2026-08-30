"""
Build a fingerprint database from a folder of audio.

Port of ``matlab_reference/main_build_database.m``.

Usage:
    python -m backend.build_db --audio data/audio_expanded --db data/fingerprints.sqlite
    python -m backend.build_db --audio data/audio_original_13 \
        --db data/validation_13.sqlite --corpus original_13

The ``--corpus`` flag is the safety rail: rows tagged ``original_13`` are the
copyrighted class tracks and exist only so the parity harness has something to
compare against. The API only ever searches ``expanded``.

Track metadata: when a manifest produced by the ingest pipeline is present it
is the source of truth for title/artist/licence. Without one (the original 13),
title and artist are parsed from the filename on a best-effort basis and
licence is left NULL -- deliberately, so nothing in the database ever claims a
licence that was not actually checked.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fingerprint import (  # noqa: E402
    DEFAULT,
    compute_spectrogram,
    find_peaks_constellation,
    generate_fingerprints,
    load_audio,
)
from fingerprint import (
    database as db,
)

AUDIO_EXTS = {".wav", ".flac", ".mp3", ".ogg", ".m4a", ".aiff", ".aif"}


def parse_title_artist(stem: str) -> tuple[str, str]:
    """
    Best-effort "Artist - Title" split for files that have no manifest entry.

    Only used for the original 13, whose filenames came from wherever they came
    from. Anything ingested through the pipeline carries real metadata, so this
    heuristic never touches the public corpus.
    """
    if " - " in stem:
        artist, title = stem.split(" - ", 1)
        return title.strip(), artist.strip()
    return stem.strip(), "Unknown"


def load_manifest(audio_dir: Path) -> dict[str, dict]:
    mpath = audio_dir.parent / "manifest.json"
    if not mpath.exists():
        return {}
    entries = json.loads(mpath.read_text()).get("tracks", [])
    return {e["filename"]: e for e in entries}


def build(audio_dir: Path, db_path: Path, corpus: str, params=DEFAULT,
          rebuild: bool = True) -> dict:
    files = sorted(p for p in audio_dir.iterdir() if p.suffix.lower() in AUDIO_EXTS)
    if not files:
        raise SystemExit(f"No audio files found in {audio_dir}")

    if rebuild and db_path.exists():
        db_path.unlink()
        for suffix in ("-wal", "-shm"):
            extra = db_path.with_name(db_path.name + suffix)
            if extra.exists():
                extra.unlink()

    conn = db.connect(db_path)
    db.check_params_signature(conn, params)
    manifest = load_manifest(audio_dir)

    print("=== Building fingerprint database ===")
    print(f"  source : {audio_dir}  ({len(files)} files)")
    print(f"  target : {db_path}  [corpus={corpus}]\n")

    t_start = time.time()
    total = 0
    for i, path in enumerate(files, 1):
        audio, fs = load_audio(path, params)
        S, _f, _t = compute_spectrogram(audio, fs, params)
        pf, pt = find_peaks_constellation(S, params)
        hashes, times = generate_fingerprints(pf, pt, params)

        meta = manifest.get(path.name, {})
        if meta:
            title, artist = meta.get("title", path.stem), meta.get("artist", "Unknown")
        else:
            title, artist = parse_title_artist(path.stem)

        tid = db.add_track(
            conn,
            title=title,
            artist=artist,
            filename=path.name,
            duration_s=len(audio) / fs,
            source_url=meta.get("source_url"),
            # The manifest names these license_id / license_name; the tracks
            # table column is `license`. Mapping explicitly here rather than
            # relying on the two schemas happening to agree -- they did not,
            # and the symptom was every track showing license=None in /tracks
            # while the manifest was perfectly correct.
            license=meta.get("license_id"),
            license_url=meta.get("license_url"),
            attribution=meta.get("attribution"),
            checksum=meta.get("checksum"),
            added_at=meta.get("date_added"),
            corpus=corpus,
        )
        db.insert_fingerprints(conn, tid, hashes, times)
        conn.commit()
        total += len(hashes)
        print(f"  {i:3d}/{len(files)}  {path.name[:50]:<50} "
              f"{len(audio)/fs:6.1f}s  {S.shape[1]:5d} frames  "
              f"{len(pf):5d} peaks  {len(hashes):6d} hashes")

    db.set_params_signature(conn, params)
    st = db.stats(conn)
    elapsed = time.time() - t_start
    print(f"\n=== Complete in {elapsed:.1f}s ===")
    print(f"  tracks={st['n_tracks']}  total_hashes={st['total_hashes']}  "
          f"unique_hashes={st['unique_hashes']}")
    conn.close()
    return {**st, "elapsed_s": elapsed}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--audio", required=True, type=Path)
    ap.add_argument("--db", required=True, type=Path)
    ap.add_argument("--corpus", default="expanded",
                    choices=["expanded", "original_13"])
    ap.add_argument("--append", action="store_true",
                    help="Add to an existing database instead of rebuilding.")
    args = ap.parse_args()
    build(args.audio, args.db, args.corpus, rebuild=not args.append)


if __name__ == "__main__":
    main()
