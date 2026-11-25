"""
Library-mode build tests: tag metadata, nested folders, and not letting one bad
file sink a whole build. Audio is synthesised and tagged on the fly.
"""

import shutil

import pytest
import soundfile as sf
from build_db import build, find_audio, parse_filename, read_tags, resolve_metadata
from fingerprint import database as db
from mutagen.flac import FLAC
from tests.conftest import chirpy_music


def _flac(path, seed, title=None, artist=None, album=None, tracknumber=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(path, chirpy_music(35.0, seed=seed), 8000, format="FLAC")
    if title or artist:
        f = FLAC(path)
        if title:
            f["title"] = title
        if artist:
            f["artist"] = artist
        if album:
            f["album"] = album
        if tracknumber:
            f["tracknumber"] = tracknumber
        f.save()


@pytest.fixture
def library(tmp_path):
    root = tmp_path / "Music"
    _flac(root / "Talking Heads" / "Remain in Light" / "04 track.flac", 1,
          title="Once in a Lifetime", artist="Talking Heads")
    _flac(root / "Ween" / "The Mollusk" / "01 track.flac", 2,
          title="Ocean Man", artist="Ween")
    # No tags: falls back to the "Artist - Title" filename heuristic.
    _flac(root / "Loose" / "Al Stewart - Year of the Cat.flac", 3)
    # Finder AppleDouble junk and a file that is not really audio.
    (root / "Ween" / "The Mollusk" / "._01 track.flac").write_bytes(b"\x00\x05\x16\x07")
    (root / "Loose" / "broken.mp3").write_bytes(b"not audio at all")
    return root


def test_tags_are_read(library):
    path = library / "Ween" / "The Mollusk" / "01 track.flac"
    tags = read_tags(path)
    assert (tags["title"], tags["artist"]) == ("Ocean Man", "Ween")


def test_untagged_file_reads_as_none(library):
    assert set(read_tags(library / "Loose" / "Al Stewart - Year of the Cat.flac").values()) == {None}


def test_find_audio_recurses_and_skips_dotfiles(library):
    names = [p.name for p in find_audio(library)]
    assert "04 track.flac" in names and "01 track.flac" in names
    assert not any(n.startswith("._") for n in names)


def test_library_build_uses_tags_then_filename_and_skips_bad_files(library, tmp_path):
    dbp = tmp_path / "library.sqlite"
    out = build(library, dbp, corpus="library")
    assert out["skipped"] == 1                       # broken.mp3

    conn = db.connect(dbp)
    got = {(t.title, t.artist) for t in db.get_tracks(conn, corpus="library")}
    assert got == {
        ("Once in a Lifetime", "Talking Heads"),
        ("Ocean Man", "Ween"),
        ("Year of the Cat", "Al Stewart"),
    }
    assert db.get_tracks(conn, corpus="expanded") == []
    # A library build never claims a licence nobody checked.
    assert all(t.license is None for t in db.get_tracks(conn, corpus="library"))


def test_album_and_track_number_tags(tmp_path):
    p = tmp_path / "a.flac"
    _flac(p, 4, title="Starman", artist="David Bowie", album="Ziggy Stardust",
          tracknumber="4/11")
    assert read_tags(p) == {"title": "Starman", "artist": "David Bowie",
                            "album": "Ziggy Stardust", "track_no": 4}


def test_numbered_filename_pattern():
    assert parse_filename("02-The Smiths-Frankly, Mr. Shankly-The Queen Is Dead") == {
        "track_no": 2, "artist": "The Smiths",
        "title": "Frankly, Mr. Shankly", "album": "The Queen Is Dead"}


def test_filename_title_tag_is_ignored_and_truncated_album_is_repaired(tmp_path):
    """A title tag that is just the filename, and a filename cut short."""
    d = tmp_path / "QUEEN"
    names = ["01-The Smiths-The Queen Is Dead-The Queen Is Dead",
             "06-The Smiths-Bigmouth Strikes Again-The Queen Is Dead",
             "09-The Smiths-There Is a Light That Never Goes Out-The Quee"]
    for i, n in enumerate(names):
        _flac(d / f"{n}.flac", 10 + i, title=n)
    metas = resolve_metadata(sorted(d.iterdir()))
    m = metas[d / f"{names[2]}.flac"]
    assert m == {"title": "There Is a Light That Never Goes Out",
                 "artist": "The Smiths", "album": "The Queen Is Dead", "track_no": 9}


@pytest.mark.skipif(shutil.which("afconvert") is None, reason="macOS afconvert only")
def test_m4a_is_transcoded(tmp_path):
    import subprocess

    src = tmp_path / "src.wav"
    sf.write(src, chirpy_music(35.0, seed=9), 8000)
    root = tmp_path / "Music"
    root.mkdir()
    subprocess.run(["afconvert", "-f", "m4af", "-d", "aac", str(src),
                    str(root / "Song.m4a")], check=True)
    out = build(root, tmp_path / "m4a.sqlite", corpus="library")
    assert out["n_tracks"] == 1 and out["skipped"] == 0
