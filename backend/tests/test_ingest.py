"""
Ingest pipeline tests.

The licence table is the part with real consequences if it is wrong, so it gets
the most coverage. Nothing here touches the network.
"""

import numpy as np
import pytest
import soundfile as sf
from fingerprint import (
    DEFAULT,
    compute_spectrogram,
    find_peaks_constellation,
    generate_fingerprints,
)
from fingerprint import database as db
from ingest.licenses import Policy, attribution_text, identify, url_for_version
from ingest.manifest import Manifest, ManifestEntry, sha256_file
from ingest.validate import validate_file
from tests.conftest import chirpy_music

# --- licences -------------------------------------------------------------

@pytest.mark.parametrize("url,expect_id,expect_policy", [
    ("https://creativecommons.org/licenses/by/4.0/", "CC-BY", Policy.AUTO_ACCEPT),
    ("https://creativecommons.org/licenses/by/3.0/", "CC-BY", Policy.AUTO_ACCEPT),
    ("https://creativecommons.org/publicdomain/zero/1.0/", "CC0-1.0", Policy.AUTO_ACCEPT),
    ("https://creativecommons.org/publicdomain/mark/1.0/", "PDM-1.0", Policy.AUTO_ACCEPT),
    ("https://creativecommons.org/licenses/by-sa/4.0/", "CC-BY-SA", Policy.REVIEW),
    ("https://creativecommons.org/licenses/by-nc/4.0/", "CC-BY-NC", Policy.AUTO_ACCEPT),
    ("https://creativecommons.org/licenses/by-nd/4.0/", "CC-BY-ND", Policy.REVIEW),
    ("https://creativecommons.org/licenses/by-nc-sa/3.0/", "CC-BY-NC-SA", Policy.REVIEW),
    ("https://creativecommons.org/licenses/by-nc-nd/4.0/", "CC-BY-NC-ND", Policy.REVIEW),
])
def test_licence_urls_resolve(url, expect_id, expect_policy):
    lic, _v = identify(license_url=url)
    assert lic.id == expect_id
    assert lic.policy is expect_policy


def test_only_attribution_terms_auto_accept():
    """
    The policy in one assertion: NoDerivatives and ShareAlike must go to
    review, never straight into the corpus. Plain NonCommercial is the one
    owner-approved exception -- not NC combined with SA or ND.
    """
    for url in ["by-nd", "by-sa", "by-nc-sa", "by-nc-nd"]:
        lic, _v = identify(f"https://creativecommons.org/licenses/{url}/4.0/")
        assert lic.policy is Policy.REVIEW, url
        assert not lic.allows_derivatives or lic.share_alike, url
    nc, _v = identify("https://creativecommons.org/licenses/by-nc/4.0/")
    assert nc.policy is Policy.AUTO_ACCEPT
    assert nc.allows_derivatives and not nc.share_alike


def test_unrecognised_licence_is_never_auto_accepted():
    """An unknown licence is not a permissive one."""
    for args in [
        dict(license_name="Totally Free For Anything"),
        dict(license_url="https://example.com/my-own-licence"),
        dict(license_name=""),
        dict(),
    ]:
        lic, _v = identify(**args)
        assert lic.policy is Policy.REVIEW
        assert lic.id == "UNKNOWN"


def test_version_is_captured_and_urls_are_version_specific():
    lic, v = identify("https://creativecommons.org/licenses/by/2.5/")
    assert v == "2.5"
    assert url_for_version(lic, v) == "https://creativecommons.org/licenses/by/2.5/"
    assert url_for_version(lic, "4.0") == "https://creativecommons.org/licenses/by/4.0/"


def test_licence_name_fallback_parses_modifiers():
    """
    Name matching must build the code from the modifiers actually present, not
    substring-match 'attribution' and hope.
    """
    lic, v = identify(license_name="Attribution Noncommercial ShareAlike (3.0)")
    assert lic.id == "CC-BY-NC-SA" and v == "3.0"
    lic2, _ = identify(license_name="Attribution (4.0)")
    assert lic2.id == "CC-BY"


def test_url_beats_a_contradictory_name():
    """The canonical URL is machine-readable; the display name is not."""
    lic, _v = identify(license_url="https://creativecommons.org/licenses/by-nd/4.0/",
                       license_name="Attribution")
    assert lic.id == "CC-BY-ND" and lic.policy is Policy.REVIEW


def test_attribution_text_is_tasl():
    lic, v = identify("https://creativecommons.org/licenses/by/3.0/")
    txt = attribution_text("Song", "Artist", lic, v, "https://example.org/t/1")
    assert "Song" in txt and "Artist" in txt
    assert "https://example.org/t/1" in txt
    assert "3.0" in txt and "/by/3.0/" in txt


# --- manifest -------------------------------------------------------------

def _entry(**kw):
    base = dict(
        filename="a.mp3", title="T", artist="A", source="ccmixter",
        source_id="1", source_url=None, download_url=None,
        license_id="CC-BY", license_name="CC BY", license_url=None,
        license_version="4.0", attribution="x", date_added="2026-01-01",
        checksum="abc", bytes=1, duration_s=60.0, samplerate=44100,
        channels=2, format="MPEG",
    )
    base.update(kw)
    return ManifestEntry(**base)


def test_manifest_roundtrip(tmp_path):
    m = Manifest(tmp_path / "m.json")
    m.add(_entry())
    m.save()
    again = Manifest(tmp_path / "m.json")
    assert len(again.entries) == 1
    assert again.entries[0].title == "T"


def test_quarantine_is_deduplicated_across_runs(tmp_path):
    """Re-running ingest must not grow the quarantine with the same track."""
    m = Manifest(tmp_path / "m.json")
    cand = {"source": "ccmixter", "source_id": "42", "title": "X"}
    for _ in range(4):
        m.add_quarantine(cand, "license_review", "BY-NC")
    assert len(m.quarantine) == 1

    m.add_quarantine({**cand, "source_id": "43"}, "license_review", "BY-NC")
    assert len(m.quarantine) == 2


def test_manifest_dedup_helpers(tmp_path):
    m = Manifest(tmp_path / "m.json")
    m.add(_entry(checksum="deadbeef", source_id="7"))
    assert m.has_checksum("deadbeef") is not None
    assert m.has_checksum("nope") is None
    assert m.has_source_id("ccmixter", "7") is not None
    assert m.has_source_id("openverse", "7") is None


def test_accepted_track_leaves_the_quarantine(tmp_path):
    m = Manifest(tmp_path / "m.json")
    m.add_quarantine({"source": "ccmixter", "source_id": "1"}, reason="license_review")
    m.add_quarantine({"source": "ccmixter", "source_id": "2"}, reason="license_review")
    assert m.remove_quarantine("ccmixter", "1")
    assert [q["source_id"] for q in m.quarantine] == ["2"]
    assert not m.remove_quarantine("ccmixter", "1")


def test_sha256_file(tmp_path):
    p = tmp_path / "f.bin"
    p.write_bytes(b"hello")
    assert sha256_file(p) == (
        "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824")


# --- validation -----------------------------------------------------------

def _write(tmp_path, name, x, fs=DEFAULT.target_fs):
    p = tmp_path / name
    sf.write(p, x, fs, subtype="PCM_16")
    return p


def test_rejects_too_short(tmp_path):
    p = _write(tmp_path, "short.wav", chirpy_music(10.0))
    assert validate_file(p).reason == "too_short"


def test_rejects_silence(tmp_path):
    p = _write(tmp_path, "silent.wav", np.zeros(DEFAULT.target_fs * 60))
    assert validate_file(p).reason == "silent"


def test_rejects_undecodable(tmp_path):
    p = tmp_path / "junk.wav"
    p.write_bytes(b"not audio at all" * 100)
    assert validate_file(p).reason == "undecodable"


def test_accepts_a_reasonable_track(tmp_path):
    p = _write(tmp_path, "ok.wav", chirpy_music(60.0))
    r = validate_file(p)
    assert r.ok, f"{r.reason}: {r.detail}"
    assert r.n_hashes > 0 and r.duration_s == pytest.approx(60.0, abs=0.1)


def test_detects_the_same_recording_at_a_different_encoding(tmp_path):
    """
    The check a checksum cannot make. The same audio re-encoded has a different
    checksum and identical music; it must still be caught.
    """
    conn = db.connect(tmp_path / "d.sqlite")
    x = chirpy_music(60.0, seed=77)
    S, _f, _t = compute_spectrogram(x, DEFAULT.target_fs, DEFAULT)
    pf, pt = find_peaks_constellation(S, DEFAULT)
    h, ht = generate_fingerprints(pf, pt, DEFAULT)
    tid = db.add_track(conn, title="Original", artist="A", filename="o.wav")
    db.insert_fingerprints(conn, tid, h, ht)
    conn.commit()

    # Same recording, quieter and slightly trimmed -- a different file entirely.
    variant = _write(tmp_path, "variant.wav", x[1000:] * 0.5)
    r = validate_file(variant, conn=conn)
    assert not r.ok
    assert r.reason == "duplicate_fingerprint"
    assert "Original" in (r.duplicate_of or "")


def test_a_different_track_is_not_a_duplicate(tmp_path):
    conn = db.connect(tmp_path / "d2.sqlite")
    x = chirpy_music(60.0, seed=1)
    S, _f, _t = compute_spectrogram(x, DEFAULT.target_fs, DEFAULT)
    pf, pt = find_peaks_constellation(S, DEFAULT)
    h, ht = generate_fingerprints(pf, pt, DEFAULT)
    tid = db.add_track(conn, title="First", artist="A", filename="1.wav")
    db.insert_fingerprints(conn, tid, h, ht)
    conn.commit()

    other = _write(tmp_path, "other.wav", chirpy_music(60.0, seed=2))
    assert validate_file(other, conn=conn).ok
