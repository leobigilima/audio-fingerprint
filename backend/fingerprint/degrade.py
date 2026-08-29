"""
Signal degradations used for robustness evaluation.

Port of ``matlab_reference/add_noise.m``.

These exist so the Python port can be evaluated under the *same* conditions the
MATLAB system was, which is the only way the two accuracy surfaces are
comparable.
"""

from __future__ import annotations

import numpy as np


def add_noise(
    audio: np.ndarray, snr_dB: float, rng: np.random.Generator | None = None
) -> np.ndarray:
    """
    Add white Gaussian noise at a specified SNR.

        SNR_dB = 10*log10(P_signal / P_noise)  =>  P_noise = P_signal / 10^(SNR/10)

    At 0 dB signal and noise have equal power; at -6 dB the noise is about 4x
    more powerful than the signal.

    Faithful to MATLAB including the final peak normalisation, which only
    triggers when the sum clips past 1.0. That normalisation is a uniform gain,
    and every subsequent stage is gain-invariant (see spectrogram.py), so it
    cannot change which hashes are produced -- but it is kept so the two
    implementations are degrading the signal identically.

    ``rng`` is threaded through rather than using global state so evaluation
    runs are reproducible; MATLAB's ``randn`` used the global stream, which is
    part of why trial-level results there were not reproducible.
    """
    rng = rng or np.random.default_rng()
    audio = np.asarray(audio, dtype=np.float64)

    signal_power = float(np.mean(audio**2))
    noise_power = signal_power / (10.0 ** (snr_dB / 10.0))
    noise = np.sqrt(noise_power) * rng.standard_normal(audio.shape)

    noisy = audio + noise
    peak = float(np.max(np.abs(noisy))) if noisy.size else 0.0
    if peak > 1.0:
        noisy = noisy / peak
    return noisy
