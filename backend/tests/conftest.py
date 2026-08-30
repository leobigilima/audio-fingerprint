"""
Shared fixtures.

EVERY TEST HERE RUNS WITHOUT AUDIO FILES. Both corpora are git-ignored, so a
test suite that needed them would fail for anyone who cloned the repository --
including CI. Signals are synthesised instead, which has the further advantage
that their correct answers are known analytically rather than by observation.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fingerprint import DEFAULT  # noqa: E402


@pytest.fixture
def params():
    return DEFAULT


@pytest.fixture
def rng():
    return np.random.default_rng(12345)


def tone(freqs, duration=20.0, fs=8000, amps=None, rng=None, noise=0.0):
    """
    Sum of sinusoids, optionally with noise -- a signal whose spectrum is known
    exactly, so peak locations can be asserted rather than eyeballed.
    """
    t = np.arange(int(duration * fs)) / fs
    amps = amps or [1.0] * len(freqs)
    x = sum(a * np.sin(2 * np.pi * f * t) for f, a in zip(freqs, amps, strict=True))
    if noise and rng is not None:
        x = x + noise * rng.standard_normal(x.shape)
    return x / (np.max(np.abs(x)) + 1e-12) * 0.9


def chirpy_music(duration=30.0, fs=8000, seed=0):
    """
    A crude stand-in for music: several notes that change over time, so the
    constellation map has structure spread across time and frequency rather
    than a few constant horizontal lines. Used where a test needs a signal that
    behaves like a track rather than like a test tone.
    """
    rng = np.random.default_rng(seed)
    t = np.arange(int(duration * fs)) / fs
    x = np.zeros_like(t)
    note_len = 0.5
    for start in np.arange(0, duration, note_len):
        idx = (t >= start) & (t < start + note_len)
        if not idx.any():
            continue
        env = np.hanning(idx.sum())
        for h in (1, 2, 3):
            f = rng.uniform(350, 900) * h
            if f < 3000:
                x[idx] += env * np.sin(2 * np.pi * f * t[idx]) / h
    return x / (np.max(np.abs(x)) + 1e-12) * 0.9
