"""
Constellation map: spectrogram -> sparse set of peak coordinates.

Port of ``matlab_reference/find_peaks_constellation.m``.

Why peaks at all (Wang 2003): a spectral peak stays a peak under EQ, codec
compression and moderate noise. Its amplitude moves; its *location* does not.
Throwing amplitude away and keeping only coordinates buys insensitivity to
volume, equalisation and mild distortion for free.

PERFORMANCE NOTE
----------------
The MATLAB source has an ``imdilate`` fast path with a nested-loop fallback,
and then does the threshold test in an unconditional nested loop over every
(freq, time) cell. Transcribing those loops into Python would be a
catastrophic performance trap -- a 5-minute track is roughly 346 x 4700 = 1.6M
cells, and a per-cell Python loop that re-slices a 31x31 neighbourhood would
take minutes per track. Both stages are therefore expressed as separable
filters over the whole array:

    local max  -> scipy.ndimage.maximum_filter   (== MATLAB imdilate + compare)
    local mean -> scipy.ndimage.uniform_filter   (== MATLAB mean(..., 'all'))

These are not approximations of the MATLAB behaviour; each is shown below to be
the exact same computation, including edge handling.

INDEXING
--------
Peak coordinates are returned ONE-BASED, matching MATLAB. This is not
cosmetic: the raw indices are packed directly into the hash, so a zero-based
port would produce a completely different (though internally consistent) hash
space and every hash-level comparison against the MATLAB database would fail.
"""

from __future__ import annotations

from typing import Tuple

import numpy as np
from scipy import ndimage

from .params import Params


def _truncated_local_mean(S: np.ndarray, hood_f: int, hood_t: int) -> np.ndarray:
    """
    Mean over the local rectangle, clamped at the array edges.

    MATLAB computes ``mean(S(f_lo:f_hi, t_lo:t_hi), 'all')`` where the bounds
    are clamped with max/min. So near an edge the window is *smaller* and the
    mean is over fewer elements -- it is not zero-padded and not reflected.

    ``uniform_filter(..., mode='constant', cval=0)`` gives sum/window_size with
    zeros outside, so multiplying by window_size recovers the truncated SUM.
    Dividing by the true count of in-bounds elements then reproduces MATLAB's
    truncated mean exactly. The count is separable (a row count times a column
    count), so it is built analytically rather than filtered.
    """
    n_f, n_t = S.shape
    size_f, size_t = 2 * hood_f + 1, 2 * hood_t + 1

    # Truncated sum over the clamped window.
    local_sum = ndimage.uniform_filter(
        S, size=(size_f, size_t), mode="constant", cval=0.0
    ) * (size_f * size_t)

    # Number of in-bounds elements per position, as an outer product.
    fi = np.arange(n_f)
    ti = np.arange(n_t)
    count_f = np.minimum(n_f - 1, fi + hood_f) - np.maximum(0, fi - hood_f) + 1
    count_t = np.minimum(n_t - 1, ti + hood_t) - np.maximum(0, ti - hood_t) + 1
    counts = np.outer(count_f, count_t).astype(np.float64)

    return local_sum / counts


def find_peaks_constellation(
    S: np.ndarray, params: Params
) -> Tuple[np.ndarray, np.ndarray]:
    """
    Extract the constellation map from a dB spectrogram.

    Returns
    -------
    (peaks_freq, peaks_time) : 1-based int arrays, ordered by time then
    frequency -- the same order MATLAB's ``find`` produces on a logical matrix
    (column-major). ``generate_fingerprints`` depends on this ordering.
    """
    if S.size == 0:
        return np.zeros(0, dtype=np.int64), np.zeros(0, dtype=np.int64)

    n_freq, n_time = S.shape
    hood_f, hood_t = int(params.peak_neighborhood[0]), int(params.peak_neighborhood[1])
    size_f, size_t = 2 * hood_f + 1, 2 * hood_t + 1

    # --- Stage 1: local maxima ----------------------------------------------
    # MATLAB: se = ones(2*hood_f+1, 2*hood_t+1); is_local_max = (S == imdilate(S, se))
    #
    # Grayscale imdilate pads with -Inf, i.e. out-of-bounds neighbours can never
    # win the max -- so cval=-inf, NOT scipy's default 'reflect'. With 'reflect'
    # a point near the edge would be compared against mirrored copies of the
    # interior and could be wrongly suppressed.
    #
    # Note this marks *every* member of a tied plateau as a maximum, which is
    # what the MATLAB equality test does too. On real audio exact ties are rare;
    # on digital silence they are not, which is why the threshold stage matters.
    S_dilated = ndimage.maximum_filter(
        S, size=(size_f, size_t), mode="constant", cval=-np.inf
    )
    is_peak = S == S_dilated

    # --- Stage 2: prominence threshold --------------------------------------
    # Survive only if the point exceeds its own local mean by peak_threshold_dB.
    local_mean = _truncated_local_mean(S, hood_f, hood_t)
    is_peak &= (S - local_mean) >= params.peak_threshold_dB
    # MATLAB clears the flag when `S - local_mean < threshold`, so the surviving
    # condition is `>=`. Keeping the boundary on the same side matters for the
    # rare exact-equality case.

    # --- Stage 3: density control -------------------------------------------
    # Cap peaks per time frame, keeping the strongest. Only frames that actually
    # exceed the cap are touched, so this loop runs over a small subset.
    counts_per_frame = is_peak.sum(axis=0)
    over = np.flatnonzero(counts_per_frame > params.max_peaks_per_frame)
    for ti in over:
        rows = np.flatnonzero(is_peak[:, ti])
        # MATLAB: [~, idx] = sort(S(col_peaks, ti), 'descend'), which is a
        # STABLE sort -- equal magnitudes keep ascending frequency order.
        # np.argsort is only stable with kind='stable', and sorting the negated
        # values preserves that tie-break direction (unlike reversing an
        # ascending stable sort, which would flip it).
        order = np.argsort(-S[rows, ti], kind="stable")
        keep = rows[order[: params.max_peaks_per_frame]]
        is_peak[:, ti] = False
        is_peak[keep, ti] = True

    # --- Collect coordinates -------------------------------------------------
    # MATLAB's [pf, pt] = find(mask) walks column-major: all peaks of time frame
    # 1 (ascending frequency), then time frame 2, and so on. np.nonzero is
    # row-major, so transpose to get the same traversal, then swap back.
    t_idx, f_idx = np.nonzero(is_peak.T)

    # +1 for MATLAB's one-based indexing -- see module docstring.
    return (f_idx + 1).astype(np.int64), (t_idx + 1).astype(np.int64)
