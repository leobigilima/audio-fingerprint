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

    freq_range: tuple[int, int] = (300, 3000)
    # Below 300 Hz: rumble and room noise, hard to localise peaks.
    # Above 3000 Hz: little energy survives lossy compression, noise-sensitive.

    # === Constellation map (peak detection) ===
    peak_neighborhood: tuple[int, int] = (15, 15)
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
    target_zone_t: tuple[int, int] = (1, 100)
    # Time offsets (in frames) of the target zone ahead of each anchor.
    # At 64 ms/frame this is 64 ms to 6.4 s ahead.
    # (The MATLAB comment still cites the pre-tuning "[2,50] = 128ms to 3.2 sec"
    # numbers; the *value* was widened to [1,100] during the fan-out fix and the
    # stale comment was never updated. See docs/origins.md.)

    target_zone_f: tuple[int, int] = (-80, 80)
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
    test_snr_values: tuple[int, ...] = (-6, -3, 0, 3, 6, 9, 12, 15)
    test_snippet_lengths: tuple[int, ...] = (3, 5, 10, 15)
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

    def replace(self, **kw) -> Params:
        """Return a copy with fields overridden (for experiments, not production)."""
        return replace(self, **kw)


DEFAULT = Params()
"""
The reference parameter set: exactly what the MATLAB system was tuned to.

Do not change these to improve the deployed demo. This object is what
validation/parity_check.py compares against, and changing it silently
invalidates the parity report. Deployment deviations go below, explicitly.
"""


# ---------------------------------------------------------------------------
# Deployment parameters
# ---------------------------------------------------------------------------

DEPLOY = DEFAULT.replace(match_threshold=9)
"""
What the live API runs with. Differs from the reference in exactly one value.

match_threshold: 5 -> 9, measured rather than guessed (8 at 113 tracks, 9
since the corpus grew to 393 -- see docs/threshold.md).

The original 5 was calibrated against a 13-track database, and the MATLAB
source said so explicitly ("For a small database (< 50 tracks), 5 is
reasonable. For larger databases, increase to reduce false positives."). The
demo corpus is 113 tracks. The asymmetry that forces the change: a true match's
score does not depend on database size, but the best FALSE match's score does,
because every extra track is another chance for coincidental hash collisions to
align.

Measured on the 113-track database using the original 13 class tracks as a
held-out impostor set -- real music the database has never seen, so any score
they earn is by construction a false alignment (validation/tune_threshold.py,
1440 genuine + 1440 impostor queries):

    threshold 5 : false-accept rate 2.85%   <- the inherited value
    threshold 8 : false-accept rate 0.00%   <- highest impostor score seen was 7

The cost of raising it is close to zero where it matters. At 15 s / 15 dB SNR
the false-reject rate is unchanged (0.8% either way); at 10 s / 15 dB it rises
2.5 points. The cost concentrates in 3-second clips at 0 dB, a condition that
already fails ~92% of the time at either threshold.

Confidently naming the WRONG song is the failure a live demo cannot survive;
asking the user to try again is not. Those costs are not symmetric, which is
why the criterion here is "lowest threshold with zero observed false accepts"
rather than an equal-error rate.

Caveat, stated because it bounds the result: the impostor population is 1440
queries drawn from only 13 distinct recordings. That is enough to show 5 is too
low, and not enough to claim the true false-accept rate at 8 is exactly zero.
Re-measure with a wider impostor set before treating 8 as final for a much
larger corpus.
"""
