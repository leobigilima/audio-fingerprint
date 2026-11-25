"""
Build a fingerprint database from a folder of audio.

Port of ``matlab_reference/main_build_database.m``.

Usage:
    python -m backend.build_db --audio data/audio_expanded --db data/fingerprints.sqlite
    python -m backend.build_db --audio data/audio_original_13 \
        --db data/validation_13.sqlite --corpus original_13
    python -m backend.build_db --audio ~/Music/Music/Media.localized \
        --db data/library.sqlite --corpus library

The ``--corpus`` flag is the safety rail: rows tagged ``original_13`` are the
copyrighted class tracks and exist only so the parity harness has something to
compare against. ``library`` is your own music collection: like the original
13 it is not redistributable, so it lives in its own database file and the API
only serves it when explicitly started with ``FINGERPRINT_CORPUS=library`` on
your own machine. The API never returns audio either way.

Track metadata, in order of trust:
  1. the ingest pipeline's manifest  -- title, artist AND licence
  2. the file's own tags (ID3, MP4, Vorbis comments) -- title and artist
  3. the filename, parsed as "Artist - Title" on a best-effort basis
Licence comes only from (1). Without a manifest it is left NULL --
deliberately, so nothing in the database ever claims a licence that was not
actually checked.

Folders are walked recursively, because a real music library is nested
Artist/Album/Track. A file that will not decode is skipped and reported rather
than aborting the build: one corrupt or DRM-protected file in a 5,000-track
library should not cost the other 4,999.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

import mutagen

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

AUDIO_EXTS = {".wav", ".flac", ".mp3", ".ogg", ".m4a", ".aac", ".aiff", ".aif"}

# soundfile (libsndfile) has no AAC/ALAC decoder, and .m4a is what iTunes and
# Apple Music libraries are mostly made of. macOS ships afconvert, which does,
# so those files are transcoded to a temporary WAV first. Only files soundfile
# cannot read take this path -- everything the parity harness validated still
# decodes exactly as before.
NEEDS_TRANSCODE = {".m4a", ".aac"}


def find_audio(audio_dir: Path) -> list[Path]:
    """
    Every audio file under ``audio_dir``, recursively, in a stable order.

    Skips dotfiles, which on macOS includes the ``._Track.mp3`` AppleDouble
    files Finder leaves on external drives. They carry the audio extension and
    contain no audio, so without this they would each be a decode failure.
    """
    return sorted(
        p for p in audio_dir.rglob("*")
        if p.is_file() and p.suffix.lower() in AUDIO_EXTS
        and not p.name.startswith(".")
    )


META_KEYS = ("title", "artist", "album", "track_no")


def read_tags(path: Path) -> dict:
    """
    title / artist / album / track_no from the file's embedded tags, None
    where absent.

    ``easy=True`` gives one key vocabulary across ID3, MP4 atoms and Vorbis
    comments. A file with unreadable tags is not an error -- it just falls
    through to the filename heuristic.
    """
    out = dict.fromkeys(META_KEYS)
    try:
        f = mutagen.File(path, easy=True)
    except Exception:
        return out
    if f is None or not f.tags:
        return out

    def first(key: str) -> str | None:
        vals = f.tags.get(key)
        return str(vals[0]).strip() or None if vals else None

    out["title"] = first("title")
    out["artist"] = first("artist") or first("albumartist")
    out["album"] = first("album")
    out["track_no"] = _track_no(first("tracknumber"))
    # Some rippers write the whole filename into the title tag and nothing
    # else. A title that is just the filename carries no information, and
    # treating it as real would hide the artist/title the filename does encode.
    if out["title"] and out["title"] == path.stem.strip()[:len(out["title"])]:
        if not out["artist"]:
            out["title"] = None
    return out


def _track_no(v: str | None) -> int | None:
    """ "3", "03" and "3/12" are all track 3. """
    m = re.match(r"\s*(\d+)", v or "")
    return int(m.group(1)) if m else None


# "01-The Smiths-Frankly, Mr. Shankly-The Queen Is Dead": number, artist,
# title, album. Artist and album may not contain a hyphen; the title may.
_NUMBERED = re.compile(r"^(\d{1,3})\s*-\s*([^-]+?)\s*-\s*(.+)\s*-\s*([^-]+?)\s*$")


def parse_filename(stem: str) -> dict:
    """Best-effort metadata from a filename, for files with no usable tags."""
    m = _NUMBERED.match(stem)
    if m:
        return {"track_no": int(m.group(1)), "artist": m.group(2).strip(),
                "title": m.group(3).strip(), "album": m.group(4).strip()}
    title, artist = parse_title_artist(stem)
    return {"title": title, "artist": artist, "album": None, "track_no": None}


def resolve_metadata(files: list[Path]) -> dict[Path, dict]:
    """
    Tags first, filename second, for every file -- then one folder-level fix.

    Filenames get truncated by whatever produced them ("...-The Quee.mp3"),
    so an album parsed from a filename is replaced by the most common album
    parsed from the other files in the same folder. Tag albums are never
    touched: they are what the file says about itself.
    """
    metas: dict[Path, dict] = {}
    from_filename: dict[Path, list[Path]] = {}
    for path in files:
        tags = read_tags(path)
        fn = parse_filename(path.stem)
        metas[path] = {k: tags[k] or fn[k] for k in META_KEYS}
        if not tags["album"] and fn["album"]:
            from_filename.setdefault(path.parent, []).append(path)
    for group in from_filename.values():
        common = Counter(metas[p]["album"] for p in group).most_common(1)[0][0]
        for p in group:
            metas[p]["album"] = common
    return metas


def load_any(path: Path, params):
    """``load_audio``, transcoding through afconvert where libsndfile cannot."""
    if path.suffix.lower() not in NEEDS_TRANSCODE:
        return load_audio(path, params)
    with tempfile.TemporaryDirectory() as tmp:
        wav = Path(tmp) / "decoded.wav"
        subprocess.run(
            ["afconvert", "-f", "WAVE", "-d", "LEI16", str(path), str(wav)],
            check=True, capture_output=True,
        )
        return load_audio(wav, params)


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
    files = find_audio(audio_dir)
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
    file_meta = resolve_metadata([p for p in files if p.name not in manifest])

    print("=== Building fingerprint database ===")
    print(f"  source : {audio_dir}  ({len(files)} files)")
    print(f"  target : {db_path}  [corpus={corpus}]\n")

    t_start = time.time()
    total = 0
    skipped: list[tuple[Path, str]] = []
    for i, path in enumerate(files, 1):
        try:
            audio, fs = load_any(path, params)
        except Exception as exc:
            skipped.append((path, f"{type(exc).__name__}: {exc}"))
            print(f"  {i:3d}/{len(files)}  {path.name[:50]:<50} SKIPPED (undecodable)")
            continue
        S, _f, _t = compute_spectrogram(audio, fs, params)
        pf, pt = find_peaks_constellation(S, params)
        hashes, times = generate_fingerprints(pf, pt, params)

        meta = manifest.get(path.name, {})
        if meta:
            title, artist = meta.get("title", path.stem), meta.get("artist", "Unknown")
            album = track_no = None
        else:
            fm = file_meta[path]
            title, artist = fm["title"], fm["artist"]
            album, track_no = fm["album"], fm["track_no"]

        tid = db.add_track(
            conn,
            title=title,
            artist=artist,
            # Relative to the build root, so two "01 Intro.mp3" files in
            # different album folders stay distinguishable.
            filename=str(path.relative_to(audio_dir)),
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
            album=album,
            track_no=track_no,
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
    if skipped:
        print(f"\n  {len(skipped)} file(s) skipped:")
        for path, why in skipped:
            print(f"    {path.relative_to(audio_dir)}  -- {why[:100]}")
    conn.close()
    return {**st, "elapsed_s": elapsed, "skipped": len(skipped)}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--audio", required=True, type=Path)
    ap.add_argument("--db", required=True, type=Path)
    ap.add_argument("--corpus", default="expanded",
                    choices=["expanded", "library", "original_13"])
    ap.add_argument("--append", action="store_true",
                    help="Add to an existing database instead of rebuilding.")
    args = ap.parse_args()
    build(args.audio.expanduser(), args.db, args.corpus, rebuild=not args.append)


if __name__ == "__main__":
    main()
