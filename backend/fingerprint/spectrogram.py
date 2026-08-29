"""
STFT -> power spectrogram in dB.

Port of ``matlab_reference/compute_spectrogram.m``.

WHY THE STFT IS COMPUTED BY HAND INSTEAD OF VIA scipy.signal.stft
-----------------------------------------------------------------
MATLAB's ``spectrogram(x, win, noverlap, nfft, fs)`` returns the *raw*
one-sided DFT of each windowed segment -- no normalisation by the window sum,
no 1/N, no PSD scaling. ``scipy.signal.stft`` and ``scipy.signal.spectrogram``
both apply a scaling factor by default, and their framing/padding conventions
differ from MATLAB's (scipy will zero-pad a trailing partial frame; MATLAB
discards it). Rather than fight two layers of convention, the framing and the
rfft are written out explicitly so they can be read against the MATLAB source
line by line.

A note on why the scaling question is less dangerous than it looks: every
downstream decision in this pipeline is invariant to a constant dB offset. Peak
picking compares a point to its neighbours, and the threshold test compares a
point to its own local mean. Both are *differences*, so a uniform gain (or a
uniform one-sided doubling of interior bins) cancels exactly. Getting the
scaling wrong would therefore not change a single hash -- but it would make the
dB numbers in plots disagree with the MATLAB figures, so it is still done
faithfully.
"""

from __future__ import annotations

from typing import Tuple

import numpy as np

from .params import Params

# MATLAB's `eps` -- the same value NumPy calls np.finfo(float).eps. Added
# inside the log to avoid log10(0) = -Inf on digitally silent frames.
_MATLAB_EPS = float(np.finfo(np.float64).eps)


def hann_periodic(n: int) -> np.ndarray:
    """
    MATLAB ``hann(n, 'periodic')``.

    Periodic (not symmetric) is the correct choice for spectral analysis: it is
    the window that tiles seamlessly under overlap-add. This equals
    ``scipy.signal.windows.hann(n, sym=False)``; written out so the formula is
    visible next to the MATLAB call it replaces.
    """
    return 0.5 * (1.0 - np.cos(2.0 * np.pi * np.arange(n) / n))


def compute_spectrogram(
    audio: np.ndarray, fs: int, params: Params
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """
    Compute the power spectrogram in dB, trimmed to the analysis band.

    Parameters
    ----------
    audio : 1-D or 2-D float array. If 2-D, channels are averaged to mono
            (MATLAB: ``mean(audio, 2)``).
    fs    : sample rate of ``audio``. Must already equal ``params.target_fs``;
            resampling is the caller's job (see ``audio_io.load_audio``), which
            mirrors how the MATLAB scripts resample before calling this.
    params: tuned parameters.

    Returns
    -------
    S : (n_freq, n_time) float64, power in dB.
    f : (n_freq,) float64, frequency axis in Hz (trimmed to freq_range).
    t : (n_time,) float64, time axis in seconds (segment midpoints).
    """
    audio = np.asarray(audio, dtype=np.float64)
    if audio.ndim > 1 and audio.shape[1] > 1:
        audio = audio.mean(axis=1)
    audio = audio.ravel()

    win_len = params.window_size
    hop = params.hop_size
    nfft = win_len
    win = hann_periodic(win_len)

    # --- Framing -------------------------------------------------------------
    # MATLAB: k = fix((Nx - noverlap) / (nwind - noverlap)).
    # Any trailing samples that cannot fill a whole window are DISCARDED, not
    # zero-padded. This matters for parity: zero-padding would append frames of
    # near-silence that produce spurious edge peaks.
    n_samples = audio.shape[0]
    n_frames = int((n_samples - params.overlap_samples) // hop)
    if n_frames < 1:
        # Too short for even one window. Return empty rather than raising, so
        # a very short query degrades to "no hashes" instead of an exception.
        f_full = np.arange(nfft // 2 + 1) * (fs / nfft)
        mask = (f_full >= params.freq_range[0]) & (f_full <= params.freq_range[1])
        return np.zeros((int(mask.sum()), 0)), f_full[mask], np.zeros(0)

    # Strided view -> (n_frames, win_len) without copying, then window it.
    # This is the vectorised equivalent of MATLAB's internal buffering loop.
    idx = np.arange(win_len)[None, :] + hop * np.arange(n_frames)[:, None]
    frames = audio[idx] * win[None, :]

    # --- One-sided DFT -------------------------------------------------------
    # rfft gives bins 0..nfft/2 inclusive, matching MATLAB's one-sided output
    # for even nfft. Transposed to (freq, time) to match MATLAB's orientation.
    S_complex = np.fft.rfft(frames, n=nfft, axis=1).T

    # Power in dB. |X|^2 is power; 10*log10 converts to decibels.
    S = 10.0 * np.log10(np.abs(S_complex) ** 2 + _MATLAB_EPS)

    # --- Axes ----------------------------------------------------------------
    f = np.arange(nfft // 2 + 1) * (fs / nfft)
    # Segment midpoints, matching MATLAB's convention. Frame *indices* are what
    # the hashes are built from, so this axis only affects human-readable time
    # reporting -- but a wrong convention would bias reported match offsets by
    # half a window (64 ms), which is visible in the UI.
    t = (np.arange(n_frames) * hop + win_len / 2.0) / fs

    # --- Trim to the analysis band -------------------------------------------
    # Inclusive on both ends, exactly as MATLAB's (f >= lo) & (f <= hi).
    # At fs=8000/nfft=1024 this keeps bins 39..384 -> 346 bins, comfortably
    # inside the 2^10 = 1024 values that freq_bits can encode.
    freq_mask = (f >= params.freq_range[0]) & (f <= params.freq_range[1])
    return S[freq_mask, :], f[freq_mask], t
