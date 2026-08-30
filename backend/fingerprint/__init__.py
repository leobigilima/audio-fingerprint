"""
Python port of the EE 30025 MATLAB audio fingerprinting system.

The reference implementation lives in ``matlab_reference/`` and is never
modified. Each module here names the MATLAB file it ports in its docstring, and
documents any place the two necessarily differ.

Pipeline:
    audio -> compute_spectrogram -> find_peaks_constellation
          -> generate_fingerprints -> database build / search
"""

from .audio_io import load_audio, probe, resample_to, to_mono
from .hashes import generate_fingerprints, unpack_hash
from .params import DEFAULT, DEPLOY, Params
from .peaks import find_peaks_constellation
from .spectrogram import compute_spectrogram, hann_periodic

__all__ = [
    "DEFAULT",
    "DEPLOY",
    "Params",
    "compute_spectrogram",
    "hann_periodic",
    "find_peaks_constellation",
    "generate_fingerprints",
    "unpack_hash",
    "load_audio",
    "to_mono",
    "resample_to",
    "probe",
    "fingerprint_audio",
]


def fingerprint_audio(audio, fs, params=DEFAULT):
    """
    Full DSP chain on an in-memory signal: audio -> (hashes, hash_times).

    Convenience wrapper used by both the database builder and the query path,
    so the two can never drift apart -- which is the property the whole
    algorithm depends on.
    """
    from .audio_io import resample_to as _resample
    from .audio_io import to_mono as _mono

    audio = _mono(audio)
    if fs != params.target_fs:
        audio = _resample(audio, fs, params.target_fs)
    S, _f, _t = compute_spectrogram(audio, params.target_fs, params)
    pf, pt = find_peaks_constellation(S, params)
    return generate_fingerprints(pf, pt, params)


from . import database  # noqa: E402
from .matcher import MatchResult, TrackScore, identify  # noqa: E402

__all__ += ["database", "identify", "MatchResult", "TrackScore"]
