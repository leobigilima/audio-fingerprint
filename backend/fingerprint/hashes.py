"""
Combinatorial hashing: constellation map -> (hash, anchor_time) pairs.

Port of ``matlab_reference/generate_fingerprints.m``, implementing Wang (2003)
section 2.2, "Fast Combinatorial Hashing".

The idea: a single peak carries little information -- about 10 bits for a
1024-bin frequency axis, which collides constantly. Pairing an anchor peak with
a peak in a target zone ahead of it yields [f1, f2, dt], roughly 30 bits, so
about a million times more specific. The cost is that a hash now needs *both*
peaks to survive degradation (p^2 rather than p), which is exactly what the
fan-out parameter buys back: with F pairings per anchor, the chance that at
least one hash from an anchor survives is p*(1-(1-p)^F), which approaches p
again for F around 10.

    Frequency
    ^
    |        x         x        <- peaks inside the target zone
    |   anchor ---->  [ target zone ]
    |     x           x    x
    +-------------------------> Time

PORT FIDELITY
-------------
The MATLAB implementation scans forward from each anchor and stops at the first
of two conditions: leaving the target zone in time, or reaching the fan-out
cap. That means the F pairs it keeps are *the F earliest qualifying peaks in
scan order*, not the F best by any measure. The vectorised version below
preserves that exact selection rule, and preserves emission order too, so the
output arrays can be compared against MATLAB's element by element rather than
only as sets.
"""

from __future__ import annotations

from typing import Tuple

import numpy as np

from .params import Params


def generate_fingerprints(
    peaks_freq: np.ndarray, peaks_time: np.ndarray, params: Params
) -> Tuple[np.ndarray, np.ndarray]:
    """
    Build 30-bit hashes from a constellation map.

    Parameters
    ----------
    peaks_freq, peaks_time : 1-based frequency/time indices from
        ``find_peaks_constellation``.

    Returns
    -------
    hashes     : (N,) uint32, packed as [f1 | f2 | dt].
    hash_times : (N,) int64, the ANCHOR's time-frame index (1-based). This is
        the value the matcher later differences against the query time to
        recover the alignment offset.
    """
    n_peaks = int(peaks_freq.shape[0])
    if n_peaks == 0:
        return np.zeros(0, dtype=np.uint32), np.zeros(0, dtype=np.int64)

    # MATLAB sorts peaks by time with a stable sort before scanning. The
    # constellation map already arrives in (time, frequency) order from
    # find(), so this sort is a no-op there -- but it is a documented
    # precondition of the forward-scan-and-break logic below (both the "past
    # the zone -> break" shortcut and the searchsorted window depend on
    # peaks_time being non-decreasing), so it is asserted rather than assumed.
    order = np.argsort(peaks_time, kind="stable")
    pt = np.asarray(peaks_time, dtype=np.int64)[order]
    pf = np.asarray(peaks_freq, dtype=np.int64)[order]

    t_min, t_max = int(params.target_zone_t[0]), int(params.target_zone_t[1])
    f_min, f_max = int(params.target_zone_f[0]), int(params.target_zone_f[1])
    fan_out = int(params.fan_out)

    freq_mask = np.uint32((1 << params.freq_bits) - 1)
    dt_mask = np.uint32((1 << params.dt_bits) - 1)
    f1_shift = params.freq_bits + params.dt_bits
    f2_shift = params.dt_bits

    # Window boundaries for every anchor at once. Because pt is sorted:
    #   lo = first index whose time is >= t_anchor + t_min   (MATLAB's `continue`
    #        on dt < t_min skips exactly this prefix)
    #   hi = first index whose time is >  t_anchor + t_max    (MATLAB's `break`)
    lo_all = np.searchsorted(pt, pt + t_min, side="left")
    hi_all = np.searchsorted(pt, pt + t_max, side="right")
    # Targets must also come strictly after the anchor in the peak list, which
    # matters only if t_min were ever set to 0.
    lo_all = np.maximum(lo_all, np.arange(n_peaks) + 1)

    out_hashes = np.empty(n_peaks * fan_out, dtype=np.uint32)
    out_times = np.empty(n_peaks * fan_out, dtype=np.int64)
    n_out = 0

    for i in range(n_peaks):
        lo, hi = lo_all[i], hi_all[i]
        if hi <= lo:
            continue

        anchor_f = pf[i]
        anchor_t = pt[i]

        df = pf[lo:hi] - anchor_f
        in_band = (df >= f_min) & (df <= f_max)
        # "First fan_out qualifying peaks in scan order" -- flatnonzero returns
        # ascending positions, so the slice takes the earliest ones, exactly as
        # MATLAB's break-on-fan_count does.
        sel = np.flatnonzero(in_band)[:fan_out]
        if sel.size == 0:
            continue

        target_f = pf[lo:hi][sel]
        dt = pt[lo:hi][sel] - anchor_t

        # Pack. The min() clamps are carried over from MATLAB; with a 346-bin
        # frequency axis and t_max=100 they never bind, but they are what stops
        # a re-tuned freq_range or target_zone_t from silently corrupting the
        # bit layout by overflowing into the neighbouring field.
        f1 = np.minimum(np.uint32(anchor_f), freq_mask)
        f2 = np.minimum(target_f.astype(np.uint32), freq_mask)
        dtv = np.minimum(dt.astype(np.uint32), dt_mask)

        k = sel.size
        out_hashes[n_out : n_out + k] = (
            (f1 << np.uint32(f1_shift)) | (f2 << np.uint32(f2_shift)) | dtv
        )
        out_times[n_out : n_out + k] = anchor_t
        n_out += k

    return out_hashes[:n_out], out_times[:n_out]


def unpack_hash(h: int, params: Params) -> Tuple[int, int, int]:
    """Inverse of the packing, for debugging and for the visualisation code."""
    dt_mask = (1 << params.dt_bits) - 1
    freq_mask = (1 << params.freq_bits) - 1
    dt = h & dt_mask
    f2 = (h >> params.dt_bits) & freq_mask
    f1 = (h >> (params.freq_bits + params.dt_bits)) & freq_mask
    return int(f1), int(f2), int(dt)
