"""
Audio loading and rate conversion.

Corresponds to the ``audioread`` + ``resample`` calls that the MATLAB scripts
perform before entering the DSP chain.

THE ONE KNOWN NUMERIC DIVERGENCE IN THIS PORT
----------------------------------------------
Everything downstream of here is deterministic integer/float arithmetic that
matches MATLAB structurally. Resampling is not. MATLAB's ``resample(x, p, q)``
designs a Kaiser-windowed polyphase FIR (beta = 5, half-length 10 x max(p,q));
``scipy.signal.resample_poly`` designs a very similar but not identical filter.
Both are excellent anti-aliasing resamplers and the outputs agree to within a
small fraction of a dB, but they are not bit-identical.

That difference propagates: a sample-level difference of order 1e-4 perturbs
the dB spectrogram slightly, and a peak sitting within a hair of the 8 dB
prominence threshold, or tied for fifth place in a frame's density cap, can
flip. So a handful of peaks differing between MATLAB and Python is EXPECTED and
is not evidence of a bad port. Wholesale differences in peak count are.

This is called out explicitly because it is the honest answer to "why isn't the
parity exact", and pretending otherwise would be the easy lie.
"""

from __future__ import annotations

from math import gcd
from pathlib import Path
from typing import Tuple

import numpy as np
import soundfile as sf
from scipy import signal

from .params import Params


def to_mono(audio: np.ndarray) -> np.ndarray:
    """MATLAB: ``if size(audio,2) > 1, audio = mean(audio, 2); end``."""
    audio = np.asarray(audio, dtype=np.float64)
    if audio.ndim > 1 and audio.shape[1] > 1:
        audio = audio.mean(axis=1)
    return audio.ravel()


def resample_to(audio: np.ndarray, fs: int, target_fs: int) -> np.ndarray:
    """
    Rational-factor resample, standing in for MATLAB's ``resample(x, p, q)``.

    p/q is reduced by the gcd first (44100 -> 8000 becomes 80/441 rather than
    8000/44100), which is what keeps the polyphase filter a sane length.
    """
    if fs == target_fs:
        return audio
    g = gcd(int(target_fs), int(fs))
    return signal.resample_poly(audio, int(target_fs) // g, int(fs) // g)


def load_audio(path: str | Path, params: Params) -> Tuple[np.ndarray, int]:
    """
    Read a file and return it mono at ``params.target_fs``.

    Order of operations: mono first, then resample. The MATLAB build script
    resamples the (possibly stereo) matrix and lets compute_spectrogram average
    afterwards, which is the opposite order -- but resampling and channel
    averaging are both linear time-invariant operations on the channel axis, so
    they commute exactly. Doing mono first simply halves the resampling work.
    """
    audio, fs = sf.read(str(path), dtype="float64", always_2d=True)
    audio = to_mono(audio)
    audio = resample_to(audio, fs, params.target_fs)
    return audio, params.target_fs


def probe(path: str | Path) -> dict:
    """Cheap header read -- used by the ingest validator before full decode."""
    info = sf.info(str(path))
    return {
        "samplerate": info.samplerate,
        "channels": info.channels,
        "frames": info.frames,
        "duration_s": info.duration,
        "format": info.format,
        "subtype": info.subtype,
    }
