"""
Matching and database tests.

Built on synthetic tracks so the correct answer -- including the exact time
offset -- is known by construction.
"""

import numpy as np
import pytest
from fingerprint import (
    DEFAULT,
    compute_spectrogram,
    find_peaks_constellation,
    generate_fingerprints,
    identify,
)
from fingerprint import (
    database as db,
)
from fingerprint.degrade import add_noise
from fingerprint.matcher import score_alignments
from tests.conftest import chirpy_music


@pytest.fixture
def synth_db(tmp_path):
    """A 6-track database of synthetic 'music', with the audio kept around."""
    conn = db.connect(tmp_path / "t.sqlite")
    audio = {}
    for i in range(6):
        x = chirpy_music(40.0, seed=100 + i)
        S, _f, _t = compute_spectrogram(x, DEFAULT.target_fs, DEFAULT)
        pf, pt = find_peaks_constellation(S, DEFAULT)
        h, ht = generate_fingerprints(pf, pt, DEFAULT)
        tid = db.add_track(conn, title=f"Track {i}", artist=f"Artist {i}",
                           filename=f"t{i}.wav", duration_s=40.0)
        db.insert_fingerprints(conn, tid, h, ht)
        audio[tid] = x
    db.set_params_signature(conn, DEFAULT)
    conn.commit()
    return conn, audio


def test_score_alignments_recovers_the_offset():
    """
    Ten hashes, all offset by the same 42 frames, plus scattered noise on
    another track. The true track must score 10 at delta=42.
    """
    query_times = np.arange(10) * 3 + 1
    pairs = np.array([[i, 1, query_times[i] + 42] for i in range(10)]
                     + [[i, 2, int(1000 * np.sin(i))] for i in range(10)],
                     dtype=np.int64)
    scored = score_alignments(pairs, query_times, DEFAULT)
    assert scored[1][0] == 10 and scored[1][1] == 42
    assert scored[2][0] < 10


def test_identifies_a_clean_excerpt_at_the_right_offset(synth_db):
    conn, audio = synth_db
    fs = DEFAULT.target_fs
    for tid, x in list(audio.items())[:3]:
        start_s = 12.0
        clip = x[int(start_s * fs): int((start_s + 10) * fs)]
        res = identify(conn, clip, fs, DEFAULT)
        assert res.matched, f"track {tid} not identified"
        assert res.best.track_id == tid
        # One frame is 64 ms; require alignment inside two frames.
        assert res.best.offset_s == pytest.approx(start_s, abs=0.13)


def test_identifies_under_noise(synth_db):
    conn, audio = synth_db
    fs = DEFAULT.target_fs
    rng = np.random.default_rng(7)
    tid, x = next(iter(audio.items()))
    clip = add_noise(x[int(10 * fs): int(25 * fs)], 6.0, rng)
    res = identify(conn, clip, fs, DEFAULT)
    assert res.matched and res.best.track_id == tid


def test_unknown_audio_is_rejected(synth_db):
    """A track the database has never seen must not be matched."""
    conn, _audio = synth_db
    stranger = chirpy_music(20.0, seed=999)
    res = identify(conn, stranger, DEFAULT.target_fs, DEFAULT)
    assert not res.matched
    assert res.best is None


def test_corpus_filter_hides_other_corpora(tmp_path):
    """
    The guard that keeps the non-redistributable original 13 unreachable
    through the API even when both corpora share a database file.
    """
    conn = db.connect(tmp_path / "c.sqlite")
    x = chirpy_music(40.0, seed=5)
    S, _f, _t = compute_spectrogram(x, DEFAULT.target_fs, DEFAULT)
    pf, pt = find_peaks_constellation(S, DEFAULT)
    h, ht = generate_fingerprints(pf, pt, DEFAULT)
    tid = db.add_track(conn, title="Private", artist="A", filename="p.wav",
                       corpus="original_13")
    db.insert_fingerprints(conn, tid, h, ht)
    conn.commit()

    clip = x[: DEFAULT.target_fs * 10]
    assert identify(conn, clip, DEFAULT.target_fs, DEFAULT).matched is True
    scoped = identify(conn, clip, DEFAULT.target_fs, DEFAULT, corpus="expanded")
    assert scoped.matched is False
    assert scoped.ranked == []


def test_track_records_never_expose_filenames(synth_db):
    """Structural check on the no-audio-egress rule."""
    conn, _audio = synth_db
    for rec in db.get_tracks(conn):
        assert not hasattr(rec, "filename")
        assert "filename" not in vars(rec)


def test_empty_query_returns_no_match(synth_db):
    conn, _audio = synth_db
    res = identify(conn, np.zeros(100), DEFAULT.target_fs, DEFAULT)
    assert not res.matched and res.query_hashes == 0


def test_params_signature_ignores_query_time_knobs():
    """
    match_threshold must NOT invalidate a database -- retuning it is exactly
    what Phase 4 does, and it cannot require a rebuild.
    """
    a = DEFAULT
    b = DEFAULT.replace(match_threshold=8)
    assert db.params_signature(a) == db.params_signature(b)

    c = DEFAULT.replace(fan_out=5)
    assert db.params_signature(a) != db.params_signature(c)


def test_mismatched_params_are_rejected_at_open(tmp_path):
    conn = db.connect(tmp_path / "m.sqlite")
    db.set_params_signature(conn, DEFAULT)
    db.check_params_signature(conn, DEFAULT.replace(match_threshold=8))  # fine
    with pytest.raises(ValueError, match="different hash-affecting"):
        db.check_params_signature(conn, DEFAULT.replace(window_size=2048))


def test_lookup_returns_all_occurrences(tmp_path):
    conn = db.connect(tmp_path / "l.sqlite")
    tid = db.add_track(conn, title="T", artist="A", filename="f.wav")
    db.insert_fingerprints(conn, tid, np.array([7, 7, 9], dtype=np.uint32),
                           np.array([1, 50, 3]))
    conn.commit()
    pairs = db.lookup(conn, np.array([7, 9, 12345], dtype=np.uint32))
    assert pairs.shape[0] == 3          # 7 appears twice, 9 once, 12345 never
    assert sorted(pairs[pairs[:, 0] == 0][:, 2].tolist()) == [1, 50]
