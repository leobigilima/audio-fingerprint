"""
Constellation map tests.

These pin the behaviours that a port can get subtly, silently wrong: the
neighbourhood being a HALF-width, the edge padding of the local max, the
edge TRUNCATION of the local mean, the density cap's tie-breaking, and 1-based
indexing. Each of these is a place where a plausible-looking implementation
produces a plausible-looking constellation that does not match the reference.
"""

import numpy as np
import pytest
from fingerprint import compute_spectrogram, find_peaks_constellation
from fingerprint.params import Params
from fingerprint.peaks import _truncated_local_mean
from tests.conftest import chirpy_music, tone


def test_indices_are_one_based(params):
    """
    Not cosmetic: peak indices are packed straight into the hash, so a
    zero-based port produces an internally consistent but incompatible hash
    space, and every hash-level comparison against MATLAB silently fails.
    """
    S, _f, _t = compute_spectrogram(chirpy_music(20.0), params.target_fs, params)
    pf, pt = find_peaks_constellation(S, params)
    assert pf.min() >= 1 and pt.min() >= 1
    assert pf.max() <= S.shape[0] and pt.max() <= S.shape[1]


def test_neighborhood_is_a_half_width():
    """
    MATLAB builds `se = ones(2*hood+1, 2*hood+1)`, so [15,15] means 31x31.
    Constructed so the answer differs between the two readings: two impulses
    12 bins apart survive under a 5x5 region (half-width 2) and cannot both
    survive under a 25x25 one (half-width 12).
    """
    S = np.full((60, 60), -100.0)
    S[20, 30] = 0.0
    S[32, 30] = -1.0          # 12 bins away, slightly weaker

    small = Params(peak_neighborhood=(2, 2), peak_threshold_dB=1.0,
                   max_peaks_per_frame=10)
    pf_s, _pt = find_peaks_constellation(S, small)
    assert len(pf_s) == 2, "half-width 2 -> 5x5 region, both impulses survive"

    big = Params(peak_neighborhood=(12, 12), peak_threshold_dB=1.0,
                 max_peaks_per_frame=10)
    pf_b, _pt = find_peaks_constellation(S, big)
    assert len(pf_b) == 1, "half-width 12 -> 25x25 region, the weaker is suppressed"
    assert pf_b[0] == 21      # 1-based index of row 20


def test_edge_peaks_are_not_suppressed_by_padding():
    """
    MATLAB's imdilate pads with -Inf, so an out-of-bounds neighbour can never
    win. scipy's default 'reflect' would mirror the interior back over the edge
    and could wrongly suppress a corner peak. This is that regression.
    """
    S = np.full((40, 40), -100.0)
    S[0, 0] = 0.0             # peak in the very corner
    p = Params(peak_neighborhood=(3, 3), peak_threshold_dB=1.0,
               max_peaks_per_frame=10)
    pf, pt = find_peaks_constellation(S, p)
    assert (1, 1) in set(zip(pf.tolist(), pt.tolist(), strict=True))


def test_local_mean_is_edge_truncated():
    """
    MATLAB clamps the slice bounds, so a window near an edge averages over
    FEWER cells -- it is not zero-padded and not reflected. On a constant
    array the truncated mean is therefore that constant everywhere, including
    the corners. A zero-padded mean would sag at the edges.
    """
    S = np.full((30, 40), 7.0)
    m = _truncated_local_mean(S, 5, 5)
    assert np.allclose(m, 7.0)

    # And it really is the mean of the clamped window, not of a padded one.
    S2 = np.arange(20 * 25, dtype=float).reshape(20, 25)
    m2 = _truncated_local_mean(S2, 3, 4)
    for (fi, ti) in [(0, 0), (0, 24), (19, 0), (10, 12), (19, 24)]:
        lo_f, hi_f = max(0, fi - 3), min(19, fi + 3)
        lo_t, hi_t = max(0, ti - 4), min(24, ti + 4)
        expected = S2[lo_f:hi_f + 1, lo_t:hi_t + 1].mean()
        assert m2[fi, ti] == pytest.approx(expected)


def test_prominence_threshold_rejects_flat_regions():
    """A point can be a local max and still not be a peak: it must clear its
    own local mean. The tallest point in a flat desert is not a mountain."""
    S = np.zeros((50, 50))
    S[25, 25] = 3.0
    strict = Params(peak_neighborhood=(5, 5), peak_threshold_dB=10.0,
                    max_peaks_per_frame=10)
    assert len(find_peaks_constellation(S, strict)[0]) == 0

    lenient = Params(peak_neighborhood=(5, 5), peak_threshold_dB=0.5,
                     max_peaks_per_frame=10)
    assert len(find_peaks_constellation(S, lenient)[0]) == 1


def test_threshold_boundary_is_inclusive():
    """
    MATLAB clears the flag when `S - local_mean < threshold`, so surviving is
    `>=`. Landing on the wrong side of that changes the constellation on exact
    ties, which is precisely when it matters.
    """
    hood = 1
    S = np.zeros((7, 7))
    S[3, 3] = 1.0
    mean_at_peak = _truncated_local_mean(S, hood, hood)[3, 3]
    exact = 1.0 - mean_at_peak

    p_eq = Params(peak_neighborhood=(hood, hood), peak_threshold_dB=exact,
                  max_peaks_per_frame=10)
    assert len(find_peaks_constellation(S, p_eq)[0]) == 1, ">= must include equality"

    p_gt = Params(peak_neighborhood=(hood, hood),
                  peak_threshold_dB=exact + 1e-9, max_peaks_per_frame=10)
    assert len(find_peaks_constellation(S, p_gt)[0]) == 0


def test_density_cap_keeps_the_strongest_per_frame():
    S = np.full((100, 3), -100.0)
    strengths = [0.0, -1.0, -2.0, -3.0, -4.0, -5.0, -6.0]
    rows = [5, 20, 35, 50, 65, 80, 95]     # spaced beyond the neighbourhood
    for r, v in zip(rows, strengths, strict=True):
        S[r, 1] = v
    p = Params(peak_neighborhood=(3, 0), peak_threshold_dB=0.5,
               max_peaks_per_frame=3)
    pf, pt = find_peaks_constellation(S, p)
    kept = sorted(pf[pt == 2].tolist())
    assert kept == [6, 21, 36], "the three strongest, 1-based"


def test_density_cap_tie_break_prefers_lower_frequency():
    """
    MATLAB's sort(...,'descend') is stable, so equal magnitudes keep ascending
    frequency order. np.argsort is only stable with kind='stable', and sorting
    the NEGATED values (rather than reversing an ascending sort) is what
    preserves the direction of that tie-break.
    """
    S = np.full((100, 3), -100.0)
    for r in (5, 25, 45, 65):
        S[r, 1] = 0.0                       # all exactly equal
    p = Params(peak_neighborhood=(3, 0), peak_threshold_dB=0.5,
               max_peaks_per_frame=2)
    pf, pt = find_peaks_constellation(S, p)
    assert sorted(pf[pt == 2].tolist()) == [6, 26]


def test_peaks_are_ordered_by_time_then_frequency(params):
    """
    MATLAB's find() on a logical matrix walks column-major. generate_fingerprints
    depends on this ordering for its forward scan and its searchsorted window.
    """
    S, _f, _t = compute_spectrogram(chirpy_music(25.0), params.target_fs, params)
    pf, pt = find_peaks_constellation(S, params)
    assert np.all(np.diff(pt) >= 0), "time must be non-decreasing"
    for t_val in np.unique(pt):
        same = pf[pt == t_val]
        assert np.all(np.diff(same) > 0), "within a frame, frequency ascends"


def test_density_cap_is_never_exceeded(params):
    S, _f, _t = compute_spectrogram(chirpy_music(30.0), params.target_fs, params)
    _pf, pt = find_peaks_constellation(S, params)
    counts = np.bincount(pt)
    assert counts.max() <= params.max_peaks_per_frame


def test_empty_spectrogram_returns_empty(params):
    pf, pt = find_peaks_constellation(np.zeros((346, 0)), params)
    assert pf.size == 0 and pt.size == 0


def test_tone_peaks_land_at_the_tone_frequency(params):
    """End-to-end analytic check: peaks of a pure tone sit at its frequency."""
    fs = params.target_fs
    S, f, _t = compute_spectrogram(
        tone([1500.0, 800.0], duration=15.0, fs=fs), fs, params)
    pf, _pt = find_peaks_constellation(S, params)
    assert len(pf) > 0
    hit = {round(f[i - 1] / 50) * 50 for i in np.unique(pf)}
    assert 1500 in hit or 800 in hit
