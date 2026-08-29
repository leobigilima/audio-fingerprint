function [S, f, t] = compute_spectrogram(audio, fs, params)
% COMPUTE_SPECTROGRAM  Compute a power spectrogram of an audio signal.
%
%   [S, f, t] = compute_spectrogram(audio, fs, params)
%
%   This function computes the Short-Time Fourier Transform (STFT) of the
%   input audio signal and returns the power spectral density in dB.
%
%   The STFT works by sliding a window across the signal, taking the FFT of
%   each windowed segment. This gives us a 2D representation: frequency vs time.
%   Think of it as breaking the signal into short chunks and asking
%   "what frequencies are present in each chunk?"
%
%   INPUTS:
%       audio  - 1D audio signal (mono)
%       fs     - Sampling rate in Hz
%       params - Struct with fields:
%                  .window_size  - FFT window length in samples (e.g., 1024)
%                  .overlap_ratio - Fraction of overlap between windows (e.g., 0.5)
%                  .freq_range   - [f_low, f_high] in Hz to keep
%
%   OUTPUTS:
%       S - Power spectrogram in dB (freq x time)
%       f - Frequency axis (Hz)
%       t - Time axis (seconds)
%
%   Concept: The window_size controls the time-frequency resolution tradeoff.
%   Larger window -> better frequency resolution, worse time resolution.
%   This is a direct consequence of the uncertainty principle in signal processing.

    % Ensure mono (take first channel if stereo)
    if size(audio, 2) > 1
        audio = mean(audio, 2);
    end

    % STFT parameters
    window_len = params.window_size;
    overlap = round(window_len * params.overlap_ratio);
    nfft = window_len;

    % Hann window reduces spectral leakage by tapering the edges of each
    % segment to zero. Without it, the sharp edges of a rectangular window
    % create artificial high-frequency content (Gibbs phenomenon).
    win = hann(window_len, 'periodic');

    % Compute STFT using MATLAB's built-in spectrogram function
    % Returns complex STFT coefficients
    [S_complex, f, t] = spectrogram(audio, win, overlap, nfft, fs);

    % Convert to power spectral density in dB
    % |X(f)|^2 gives power; 10*log10 converts to decibels
    S = 10 * log10(abs(S_complex).^2 + eps);
    % eps is added to avoid log(0) = -Inf

    % Trim to desired frequency range
    freq_mask = (f >= params.freq_range(1)) & (f <= params.freq_range(2));
    S = S(freq_mask, :);
    f = f(freq_mask);
end
