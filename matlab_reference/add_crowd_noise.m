function noisy_audio = add_crowd_noise(clean_audio, snr_dB, crowd_noise, crowd_fs, target_fs)
% ADD_CROWD_NOISE  Add real crowd noise to audio at a specified SNR.
%
%   noisy_audio = add_crowd_noise(clean_audio, snr_dB, crowd_noise, crowd_fs, target_fs)
%
%   Inputs:
%       clean_audio  - Clean audio signal (column vector, at target_fs)
%       snr_dB       - Desired signal-to-noise ratio in dB
%       crowd_noise  - Full crowd noise recording (raw, at crowd_fs)
%       crowd_fs     - Sample rate of the crowd noise file
%       target_fs    - Target sample rate of the system (e.g. 8000)
%
%   The function resamples the noise, trims the ramp-up and fade-out,
%   extracts a random segment, and scales it to achieve the desired SNR.
%
%   This follows Wang (2003), who used pub noise for realistic evaluation.

    % Resample crowd noise to match system sample rate
    if crowd_fs ~= target_fs
        crowd_noise = resample(crowd_noise, target_fs, crowd_fs);
    end

    % Trim: skip first 10 sec (ramp-up) and last 5 sec (fade-out)
    skip_start = 10 * target_fs;
    skip_end = 5 * target_fs;
    crowd_noise = crowd_noise(skip_start+1 : end-skip_end);

    % Make sure we have enough noise
    n_needed = length(clean_audio);
    if length(crowd_noise) < n_needed
        n_reps = ceil(n_needed / length(crowd_noise));
        crowd_noise = repmat(crowd_noise, n_reps, 1);
    end

    % Pick a random starting point in the usable noise
    max_start = length(crowd_noise) - n_needed;
    if max_start > 0
        start_idx = randi(max_start);
    else
        start_idx = 1;
    end
    noise_segment = crowd_noise(start_idx:start_idx + n_needed - 1);

    % Scale noise to achieve desired SNR
    signal_power = mean(clean_audio.^2);
    noise_power = mean(noise_segment.^2);
    desired_noise_power = signal_power / (10^(snr_dB / 10));
    scale_factor = sqrt(desired_noise_power / noise_power);

    noisy_audio = clean_audio + scale_factor * noise_segment;
end