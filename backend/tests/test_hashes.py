"""
Combinatorial hashing tests.

The subtle property under test is the SELECTION RULE. MATLAB scans forward from
each anchor and stops at the first of two conditions -- leaving the target zone
in time, or reaching the fan-out cap -- so the pairs it keeps are the F
EARLIEST qualifying peaks in scan order, not the F closest or the F strongest.
A vectorised port that picked differently would produce the right NUMBER of
hashes with the wrong values.
"""

import numpy as np
from fingerprint import DEFAULT, generate_fingerprints, unpack_hash
from fingerprint.params import Params


def make_peaks(pairs):
    """pairs: list of (freq, time), 1-based, given in (time, freq) order."""
    pf = np.array([p[0] for p in pairs], dtype=np.int64)
    pt = np.array([p[1] for p in pairs], dtype=np.int64)
    return pf, pt


def test_pack_unpack_roundtrip():
    p = DEFAULT
    for f1, f2, dt in [(1, 1, 1), (346, 346, 100), (7, 300, 42), (1023, 1023, 1023)]:
        h = (np.uint32(f1) << np.uint32(20)) | (np.uint32(f2) << np.uint32(10)) | np.uint32(dt)
        assert unpack_hash(int(h), p) == (f1, f2, dt)


def test_hash_field_layout():
    """[f1 (10) | f2 (10) | dt (10)] -- 30 bits, fits uint32."""
    # df must stay inside target_zone_f = (-80, 80); 100 -> 150 is +50.
    pf, pt = make_peaks([(100, 1), (150, 6)])
    h, ht = generate_fingerprints(pf, pt, DEFAULT)
    assert h.dtype == np.uint32
    assert len(h) == 1
    assert unpack_hash(int(h[0]), DEFAULT) == (100, 150, 5)
    assert ht[0] == 1, "hash_time is the ANCHOR's frame, not the target's"


def test_all_hashes_fit_in_30_bits():
    rng = np.random.default_rng(0)
    pt = np.sort(rng.integers(1, 500, 400))
    pf = rng.integers(1, 347, 400)
    order = np.lexsort((pf, pt))
    h, _ht = generate_fingerprints(pf[order], pt[order], DEFAULT)
    assert int(h.max()) < (1 << 30)


def test_target_zone_time_bounds_are_inclusive():
    p = Params(target_zone_t=(2, 5), target_zone_f=(-500, 500), fan_out=100)
    anchor = (50, 10)
    for dt, should_pair in [(1, False), (2, True), (5, True), (6, False)]:
        pf, pt = make_peaks([anchor, (60, 10 + dt)])
        h, _ht = generate_fingerprints(pf, pt, p)
        assert (len(h) == 1) is should_pair, f"dt={dt}"


def test_target_zone_freq_bounds_are_inclusive():
    p = Params(target_zone_t=(1, 100), target_zone_f=(-10, 10), fan_out=100)
    for df, should_pair in [(-11, False), (-10, True), (10, True), (11, False)]:
        pf, pt = make_peaks([(100, 1), (100 + df, 5)])
        h, _ht = generate_fingerprints(pf, pt, p)
        assert (len(h) == 1) is should_pair, f"df={df}"


def test_fan_out_keeps_the_earliest_qualifying_targets():
    """
    THE selection-rule test. Six candidates are in the zone; fan_out is 3.
    MATLAB's break-on-count keeps the three EARLIEST in scan order. A port that
    kept the three nearest in frequency, or the three last, passes a naive
    count check and fails here.
    """
    anchor = (100, 1)
    targets = [(110, 5), (120, 6), (130, 7), (140, 8), (150, 9), (160, 10)]
    pf, pt = make_peaks([anchor] + targets)
    p = Params(target_zone_t=(1, 100), target_zone_f=(-80, 80), fan_out=3)
    h, ht = generate_fingerprints(pf, pt, p)
    # Every peak is an anchor, so isolate the one under test (frame 1).
    got = [unpack_hash(int(x), p) for x, t in zip(h, ht, strict=True) if t == 1]
    assert got == [(100, 110, 4), (100, 120, 5), (100, 130, 6)]


def test_fan_out_skips_out_of_band_targets_without_consuming_budget():
    """
    Out-of-frequency-band peaks are `continue`d, not counted against fan_out.
    So an anchor still gets its full quota from the peaks that do qualify.
    """
    anchor = (100, 1)
    # Band is +/-20 around anchor freq 100, so 80..120 qualifies and 300 does
    # not. Three in-band targets are supplied, interleaved with two that are
    # out of band; all three should still be paired.
    targets = [(300, 5), (110, 6), (300, 7), (120, 8), (115, 9)]
    pf, pt = make_peaks([anchor] + targets)
    p = Params(target_zone_t=(1, 100), target_zone_f=(-20, 20), fan_out=3)
    h, ht = generate_fingerprints(pf, pt, p)
    got = [unpack_hash(int(x), p) for x, t in zip(h, ht, strict=True) if t == 1]
    assert got == [(100, 110, 5), (100, 120, 7), (100, 115, 8)]


def test_peaks_at_the_same_time_are_never_paired():
    """dt = 0 is below target_zone_t[0] = 1, so simultaneous peaks never pair."""
    pf, pt = make_peaks([(100, 5), (200, 5), (300, 5)])
    h, _ht = generate_fingerprints(pf, pt, DEFAULT)
    assert len(h) == 0


def test_pairing_is_forward_in_time_only():
    """The target zone is strictly ahead of the anchor -- the scheme is causal."""
    pf, pt = make_peaks([(100, 1), (110, 20)])
    h, ht = generate_fingerprints(pf, pt, DEFAULT)
    assert len(h) == 1
    f1, f2, dt = unpack_hash(int(h[0]), DEFAULT)
    assert (f1, f2, dt) == (100, 110, 19) and ht[0] == 1


def test_emission_order_is_anchor_then_scan():
    """
    Hashes come out in anchor order, and within an anchor in scan order. This
    is what lets the parity harness compare arrays element-by-element rather
    than only as sets.
    """
    pf, pt = make_peaks([(100, 1), (110, 3), (120, 5)])
    p = Params(target_zone_t=(1, 100), target_zone_f=(-80, 80), fan_out=10)
    h, ht = generate_fingerprints(pf, pt, p)
    assert [unpack_hash(int(x), p) for x in h] == [
        (100, 110, 2), (100, 120, 4), (110, 120, 2),
    ]
    assert ht.tolist() == [1, 1, 3]


def test_no_peaks_gives_no_hashes():
    h, ht = generate_fingerprints(np.zeros(0, dtype=np.int64),
                                  np.zeros(0, dtype=np.int64), DEFAULT)
    assert len(h) == 0 and len(ht) == 0


def test_fan_out_never_exceeded():
    rng = np.random.default_rng(3)
    pt = np.sort(rng.integers(1, 300, 600))
    pf = rng.integers(1, 347, 600)
    order = np.lexsort((pf, pt))
    pf, pt = pf[order], pt[order]
    h, ht = generate_fingerprints(pf, pt, DEFAULT)
    # No anchor time may contribute more than fan_out * (peaks at that time).
    counts = {}
    for t in ht:
        counts[int(t)] = counts.get(int(t), 0) + 1
    peaks_at = {int(t): int((pt == t).sum()) for t in np.unique(pt)}
    for t, c in counts.items():
        assert c <= DEFAULT.fan_out * peaks_at[t]


def test_clamping_prevents_field_overflow():
    """
    The min() clamps carried over from MATLAB do not bind at the current
    parameters, but they are what stops a re-tuned freq_range from corrupting
    the bit layout by spilling one field into the next.
    """
    p = Params(freq_bits=4, dt_bits=4, target_zone_t=(1, 100),
               target_zone_f=(-500, 500), fan_out=10)
    pf, pt = make_peaks([(100, 1), (200, 50)])   # both exceed 2^4-1 = 15
    h, _ht = generate_fingerprints(pf, pt, p)
    f1, f2, dt = unpack_hash(int(h[0]), p)
    assert (f1, f2, dt) == (15, 15, 15), "clamped, not wrapped"
