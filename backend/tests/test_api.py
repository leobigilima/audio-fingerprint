"""
API tests.

The important ones are not about happy-path JSON shape -- they are about the
no-audio-egress rule. Those are asserted directly rather than assumed from the
implementation, because they are the guarantees the project actually makes.
"""

import io

import numpy as np
import pytest
import soundfile as sf
from fingerprint import (
    DEFAULT,
    compute_spectrogram,
    find_peaks_constellation,
    generate_fingerprints,
)
from fingerprint import (
    database as db,
)
from tests.conftest import chirpy_music


@pytest.fixture
def client(tmp_path, monkeypatch):
    """A live API over a small synthetic database, with one hidden corpus."""
    dbp = tmp_path / "api.sqlite"
    conn = db.connect(dbp)
    audio = {}
    for i in range(4):
        x = chirpy_music(40.0, seed=200 + i)
        S, _f, _t = compute_spectrogram(x, DEFAULT.target_fs, DEFAULT)
        pf, pt = find_peaks_constellation(S, DEFAULT)
        h, ht = generate_fingerprints(pf, pt, DEFAULT)
        tid = db.add_track(
            conn, title=f"Song {i}", artist=f"Band {i}", filename=f"secret{i}.mp3",
            duration_s=40.0, corpus="expanded",
            license="CC-BY", license_url="https://creativecommons.org/licenses/by/4.0/",
            attribution=f'"Song {i}" by Band {i} licensed under CC BY 4.0',
            source_url="https://example.org/t",
        )
        db.insert_fingerprints(conn, tid, h, ht)
        audio[tid] = x

    # A track in the corpus the API must never search.
    hidden = chirpy_music(40.0, seed=555)
    S, _f, _t = compute_spectrogram(hidden, DEFAULT.target_fs, DEFAULT)
    pf, pt = find_peaks_constellation(S, DEFAULT)
    h, ht = generate_fingerprints(pf, pt, DEFAULT)
    htid = db.add_track(conn, title="Private Track", artist="Nobody",
                        filename="private.wav", corpus="original_13")
    db.insert_fingerprints(conn, htid, h, ht)
    db.set_params_signature(conn, DEFAULT)
    conn.commit()
    conn.close()

    monkeypatch.setenv("FINGERPRINT_DB", str(dbp))
    import importlib

    import api.app as app_mod
    importlib.reload(app_mod)
    from fastapi.testclient import TestClient
    return TestClient(app_mod.app), audio, hidden


def wav_bytes(x, fs=DEFAULT.target_fs):
    b = io.BytesIO()
    sf.write(b, x, fs, format="WAV", subtype="PCM_16")
    b.seek(0)
    return b


def test_health(client):
    c, _a, _h = client
    d = c.get("/health").json()
    assert d["status"] == "ok"
    assert d["n_tracks"] == 5          # 4 served + 1 hidden
    assert d["served_tracks"] == 4     # only the served corpus


def test_tracks_excludes_hidden_corpus_and_filenames(client):
    c, _a, _h = client
    tracks = c.get("/tracks").json()
    assert len(tracks) == 4
    assert all("Private" not in t["title"] for t in tracks)
    for t in tracks:
        assert "filename" not in t, "filename must never reach a client"
        assert t["license"] == "CC-BY"
        assert t["attribution"]


def test_identify_returns_metadata_only(client):
    c, audio, _h = client
    tid, x = next(iter(audio.items()))
    fs = DEFAULT.target_fs
    r = c.post("/identify", files={"file": ("q.wav", wav_bytes(x[fs*8:fs*18]), "audio/wav")})
    assert r.status_code == 200
    d = r.json()
    assert d["matched"] is True
    assert d["offset_s"] == pytest.approx(8.0, abs=0.15)
    assert d["attribution"]["license"] == "CC-BY"
    assert d["search_url"].startswith("https://")

    # The response must carry nothing that points at audio.
    blob = str(d).lower()
    assert "secret" not in blob and ".mp3" not in blob and ".wav" not in blob
    assert "filename" not in d and "path" not in d


def test_identify_will_not_match_the_hidden_corpus(client):
    """
    The whole point of the corpus tag: audio that IS fingerprinted in the
    database is still unreachable through the API.
    """
    c, _a, hidden = client
    fs = DEFAULT.target_fs
    r = c.post("/identify",
               files={"file": ("q.wav", wav_bytes(hidden[fs*5:fs*20]), "audio/wav")})
    d = r.json()
    assert d["matched"] is False
    assert all("Private" not in x["title"] for x in d["runners_up"])


def test_identify_uses_the_deployed_threshold(client):
    c, audio, _h = client
    _tid, x = next(iter(audio.items()))
    r = c.post("/identify", files={"file": ("q.wav", wav_bytes(x[:80000]), "audio/wav")})
    assert r.json()["threshold"] == 9, "API must run DEPLOY, not the reference 5"


def test_unknown_audio_reports_no_match(client):
    c, _a, _h = client
    stranger = chirpy_music(15.0, seed=31337)
    d = c.post("/identify",
               files={"file": ("q.wav", wav_bytes(stranger), "audio/wav")}).json()
    assert d["matched"] is False
    assert d["title"] is None


@pytest.mark.parametrize("payload,expected", [
    (b"", 400),
    (b"\x1aE\xdf\xa3 webm-ish junk" * 50, 415),
])
def test_bad_uploads_are_rejected(client, payload, expected):
    c, _a, _h = client
    r = c.post("/identify", files={"file": ("x.bin", io.BytesIO(payload), "application/octet-stream")})
    assert r.status_code == expected


def test_clip_length_limits(client):
    c, _a, _h = client
    fs = DEFAULT.target_fs
    too_short = c.post("/identify",
                       files={"file": ("s.wav", wav_bytes(np.zeros(fs // 8)), "audio/wav")})
    assert too_short.status_code == 400
    too_long = c.post("/identify",
                      files={"file": ("l.wav", wav_bytes(np.zeros(fs * 45)), "audio/wav")})
    assert too_long.status_code == 413


def test_accepts_resampling_from_other_rates(client):
    """A browser that uploads 44.1 kHz instead of 8 kHz must still work."""
    c, audio, _h = client
    from scipy import signal
    _tid, x = next(iter(audio.items()))
    fs = DEFAULT.target_fs
    clip = x[fs * 10: fs * 22]
    up = signal.resample_poly(clip, 441, 80)     # 8k -> 44.1k
    d = c.post("/identify",
               files={"file": ("q.wav", wav_bytes(up, 44100), "audio/wav")}).json()
    assert d["matched"] is True
