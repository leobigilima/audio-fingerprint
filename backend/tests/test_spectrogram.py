"""
Spectrogram tests.

These are ANALYTIC checks: the input is a signal whose spectrum is known in
closed form, so the assertions are about what the maths says should happen, not
about what this implementation happened to produce. That property is what makes
them useful independently of the MATLAB parity harness -- they would catch a
port that was self-consistently wrong.
"""

import numpy as np
import pytest
from fingerprint import compute_spectrogram, hann_periodic
from scipy import signal as sps
from tests.conftest import tone


def test_hann_matches_scipy_periodic():
    """MATLAB's hann(N,'periodic') is scipy's hann(N, sym=False)."""
    for n in (16, 256, 1024):
        assert np.allclose(hann_periodic(n), sps.windows.hann(n, sym=False))


def test_hann_is_periodic_not_symmetric():
    """
    The distinction is not pedantic -- the symmetric window is a different
    window, and using it would shift every spectral estimate slightly.
    """
    w = hann_periodic(8)
    assert w[0] == pytest.approx(0.0)
    assert w[-1] != pytest.approx(0.0)   # symmetric would end at 0


def test_frame_count_discards_trailing_partial_window(params):
    """
    MATLAB: k = fix((Nx - noverlap) / (nwind - noverlap)). Trailing samples that
    cannot fill a window are DROPPED, never zero-padded -- padding would append
    near-silent frames that generate spurious edge peaks.
    """
    fs = params.target_fs
    for n_samples in (8000, 8192, 12345, 100000):
        x = np.zeros(n_samples)
        S, _f, t = compute_spectrogram(x, fs, params)
        expected = (n_samples - params.overlap_samples) // params.hop_size
        assert S.shape[1] == expected
        assert t.shape[0] == expected


def test_frequency_axis_and_band_trim(params):
    """346 bins from 304.6875 Hz to 3000 Hz, inclusive at both ends."""
    S, f, _t = compute_spectrogram(np.zeros(80000), params.target_fs, params)
    assert S.shape[0] == f.shape[0] == 346
    assert f[0] == pytest.approx(304.6875)
    assert f[-1] == pytest.approx(3000.0)
    assert np.allclose(np.diff(f), 8000 / 1024)


def test_tone_lands_in_the_correct_bin(params):
    """
    A 1000 Hz sinusoid must peak in the bin nearest 1000 Hz. This is the check
    that would catch an off-by-one in the band trim or a transposed axis.
    """
    fs = params.target_fs
    S, f, _t = compute_spectrogram(tone([1000.0], duration=5.0, fs=fs), fs, params)
    peak_bin = int(np.argmax(S.mean(axis=1)))
    assert f[peak_bin] == pytest.approx(1000.0, abs=8.0)   # within one bin


def test_multiple_tones_all_resolved(params):
    fs = params.target_fs
    freqs = [400.0, 1200.0, 2400.0]
    S, f, _t = compute_spectrogram(tone(freqs, duration=5.0, fs=fs), fs, params)
    mean_spec = S.mean(axis=1)
    for target in freqs:
        bin_idx = int(np.argmin(np.abs(f - target)))
        local = mean_spec[max(0, bin_idx - 2): bin_idx + 3]
        # Each tone should stand well clear of the median of the spectrum.
        assert local.max() > np.median(mean_spec) + 20


def test_gain_invariance_is_a_constant_db_offset(params):
    """
    Scaling the input by a constant shifts the whole dB spectrogram by a
    constant. Every downstream decision is a DIFFERENCE (local max, local mean),
    so this is why peak picking is immune to volume -- and why a scaling
    mismatch against MATLAB could not change a single hash.
    """
    fs = params.target_fs
    x = tone([600.0, 1500.0], duration=4.0, fs=fs)
    S1, _f, _t = compute_spectrogram(x, fs, params)
    S2, _f, _t = compute_spectrogram(x * 0.1, fs, params)
    delta = S2 - S1

    # Invariance is exact everywhere the signal is above the eps floor that
    # compute_spectrogram adds inside the log. In the very quietest bins eps
    # stops being negligible relative to the (now 100x smaller) power, so the
    # offset drifts by a fraction of a dB. Quantifying that rather than
    # asserting perfection: the drift is bounded and one-directional.
    assert delta.min() >= 20 * np.log10(0.1) - 1e-6
    assert delta.max() <= 20 * np.log10(0.1) + 0.5

    # On bins carrying real energy the invariance is exact to numerical
    # precision, which is the property peak picking actually relies on.
    #
    # "Real energy" here means within 80 dB of the loudest bin. That is not an
    # arbitrary cutoff: peaks must clear their local mean by 8 dB and only the
    # top 5 per frame survive, so nothing 80 dB down was ever going to become a
    # peak. Below that the eps floor dominates -- for this signal the median
    # bin sits near -100 dB, deep inside the floor.
    loud = S1 > (S1.max() - 80.0)
    assert loud.mean() > 0.05, "test signal should have some loud bins"
    assert np.std(delta[loud]) < 1e-6
    assert np.mean(delta[loud]) == pytest.approx(20 * np.log10(0.1), abs=1e-6)


def test_silence_does_not_produce_infinities(params):
    """MATLAB adds eps inside the log; without it silence gives -Inf."""
    S, _f, _t = compute_spectrogram(np.zeros(50000), params.target_fs, params)
    assert np.all(np.isfinite(S))


def test_too_short_input_returns_empty_not_an_exception(params):
    """A sub-window query should degrade to 'no hashes', not crash the API."""
    S, f, t = compute_spectrogram(np.zeros(100), params.target_fs, params)
    assert S.shape == (346, 0)
    assert t.shape == (0,)


def test_stereo_is_averaged_to_mono(params):
    fs = params.target_fs
    left = tone([700.0], duration=3.0, fs=fs)
    stereo = np.stack([left, left], axis=1)
    S_mono, _f, _t = compute_spectrogram(left, fs, params)
    S_stereo, _f, _t = compute_spectrogram(stereo, fs, params)
    assert np.allclose(S_mono, S_stereo)
