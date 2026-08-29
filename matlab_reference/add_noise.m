function noisy_audio = add_noise(audio, snr_dB)
% ADD_NOISE  Add white Gaussian noise to audio at a specified SNR.
%
%   noisy_audio = add_noise(audio, snr_dB)
%
%   SNR (Signal-to-Noise Ratio) in dB is defined as:
%       SNR = 10 * log10(P_signal / P_noise)
%
%   where P_signal and P_noise are the average powers of the signal and noise.
%
%   Rearranging: P_noise = P_signal / 10^(SNR/10)
%
%   So for SNR = 0 dB, signal and noise have equal power.
%   For SNR = 10 dB, signal is 10x more powerful than noise.
%   For SNR = -6 dB, noise is ~4x more powerful than signal (very noisy!).
%
%   Wang (2003) tests down to -15 dB SNR and shows the algorithm can still
%   identify 15-second clips at about 50% accuracy even at very low SNR.
%
%   INPUTS:
%       audio  - Clean audio signal (column vector)
%       snr_dB - Desired signal-to-noise ratio in decibels
%
%   OUTPUTS:
%       noisy_audio - Audio with additive white Gaussian noise

    % Compute signal power: P = (1/N) * sum(x^2)
    signal_power = mean(audio.^2);

    % Compute required noise power from SNR definition
    % SNR_dB = 10*log10(P_signal/P_noise)  =>  P_noise = P_signal / 10^(SNR/10)
    noise_power = signal_power / (10^(snr_dB / 10));

    % Generate white Gaussian noise with the computed power
    % randn generates N(0,1); multiplying by sqrt(P) gives N(0, P)
    % since Var(a*X) = a^2 * Var(X), and power = variance for zero-mean signals
    noise = sqrt(noise_power) * randn(size(audio));

    % Add noise to signal (linear superposition)
    noisy_audio = audio + noise;

    % Optional: normalize to prevent clipping
    peak_val = max(abs(noisy_audio));
    if peak_val > 1.0
        noisy_audio = noisy_audio / peak_val;
    end
end
