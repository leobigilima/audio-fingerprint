"""
Parameters for the fingerprinting pipeline.

This is a direct port of ``matlab_reference/get_default_params.m``. The values
are NOT defaults in the "reasonable starting point" sense -- they are the
*tuned* values that the original EE 30025 system was evaluated with, and the
parity validation in ``validation/`` only means anything if they stay
identical. Treat a change here as a change to the reference system, and re-run
the parity report afterwards.

The rationale comments are carried over from the MATLAB source (which
documented the "why" inline) and extended where the port had to make a
decision MATLAB made implicitly.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Tuple


@dataclass(frozen=True)
class Params:
    """Tuned parameters of the reference system. Frozen: see module docstring."""

    # === Audio preprocessing ===
    target_fs: int = 8000
    # 8 kHz is sufficient for music fingerprinting because most distinctive
    # spectral features live below 4 kHz (the Nyquist limit here). Lower rate
    # = smaller spectrograms = faster processing.

    # === Spectrogram ===
    window_size: int = 1024
    # At 8 kHz, 1024 samples = 128 ms per frame.
    # Frequency resolution = fs / window_size = 8000/1024 = 7.8125 Hz per bin.

    overlap_ratio: float = 0.5
    # 50% overlap -> hop size = 512 samples = 64 ms per frame.

    freq_range: Tuple[int, int] = (300, 3000)
    # Below 300 Hz: rumble and room noise, hard to localise peaks.
    # Above 3000 Hz: little energy survives lossy compression, noise-sensitive.

    # === Constellation map (peak detection) ===
    peak_neighborhood: Tuple[int, int] = (15, 15)
    # (freq_bins, time_frames). NOTE, and this matters for the port: the MATLAB
    # code uses these as neighbourhood HALF-widths --
    #     se = ones(2*hood_f + 1, 2*hood_t + 1)
    # so [15, 15] means a 31x31 structuring element, not 15x15. The MATLAB
    # comment describing it as "neighborhood size" is loose; the code is the
    # spec, so the port follows the code.

    peak_threshold_dB: float = 8.0
    # A local maximum must also sit this far above its local MEAN to survive.
    # Requires a mountain to be tall relative to its plateau, not merely the
    # tallest point in a flat desert.

    max_peaks_per_frame: int = 5
    # Wang emphasises uniform time-frequency coverage; this caps density so one
    # loud region cannot dominate the constellation.

    # === Combinatorial hashing ===
    target_zone_t: Tuple[int, int] = (1, 100)
    # Time offsets (in frames) of the target zone ahead of each anchor.
    # At 64 ms/frame this is 64 ms to 6.4 s ahead.
    # (The MATLAB comment still cites the pre-tuning "[2,50] = 128ms to 3.2 sec"
    # numbers; the *value* was widened to [1,100] during the fan-out fix and the
    # stale comment was never updated. See docs/origins.md.)

    target_zone_f: Tuple[int, int] = (-80, 80)
    # Symmetric in frequency: pair with peaks both above and below the anchor.

    fan_out: int = 10
    # Wang's F. More hashes per anchor = more chances one survives degradation,
    # at proportional storage cost.

    freq_bits: int = 10
    dt_bits: int = 10
    # Hash layout: [f1 (10) | f2 (10) | dt (10)] = 30 bits, fits in uint32.

    # === Search / matching ===
    match_threshold: int = 5
    # Minimum histogram peak (count of time-aligned matching hashes) to declare
    # a match. Calibrated by the original project against a 13-track database.
    #
    # THIS DOES NOT AUTOMATICALLY HOLD AS THE DATABASE GROWS. The number of
    # coincidental hash collisions scales with database size, so the noise
    # floor that 5 was chosen to clear rises too. Re-measure it empirically on
    # the expanded corpus (Phase 4) rather than assuming it transfers.

    # === Evaluation ===
    test_snr_values: Tuple[int, ...] = (-6, -3, 0, 3, 6, 9, 12, 15)
    test_snippet_lengths: Tuple[int, ...] = (3, 5, 10, 15)
    test_trials_per_condition: int = 10

    # ---- derived quantities -------------------------------------------------

    @property
    def hop_size(self) -> int:
        """Samples advanced between consecutive STFT frames."""
        return self.window_size - self.overlap_samples

    @property
    def overlap_samples(self) -> int:
        """MATLAB: overlap = round(window_len * params.overlap_ratio)."""
        return int(round(self.window_size * self.overlap_ratio))

    @property
    def frame_duration_s(self) -> float:
        """Seconds of audio advanced per frame -- converts frame offsets to time."""
        return self.hop_size / self.target_fs

    def replace(self, **kw) -> "Params":
        """Return a copy with fields overridden (for experiments, not production)."""
        return replace(self, **kw)


DEFAULT = Params()
