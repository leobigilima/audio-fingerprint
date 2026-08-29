function params = get_default_params()
% GET_DEFAULT_PARAMS  Return default parameters for the fingerprinting system.
%
%   params = get_default_params()
%
%   All tunable parameters are centralized here for easy experimentation.
%   Each parameter is documented with its role and how changing it affects
%   the system's behavior.
%
%   The design philosophy follows Wang (2003): balance between hash entropy
%   (specificity) and robustness (reproducibility under degradation).

    % === Audio Preprocessing ===
    params.target_fs = 8000;       % Target sample rate (Hz)
    % 8 kHz is sufficient for music fingerprinting because most distinctive
    % spectral features live below 4 kHz (Nyquist limit at 8 kHz).
    % Lower sample rate = smaller spectrograms = faster processing.
    % For higher fidelity, try 11025 or 16000.

    % === Spectrogram Parameters ===
    params.window_size = 1024;     % FFT window length in samples
    % At 8 kHz, 1024 samples = 128 ms per frame.
    % Frequency resolution = fs / window_size = 8000/1024 ≈ 7.8 Hz per bin
    % Time resolution depends on overlap.

    params.overlap_ratio = 0.5;    % 50% overlap between consecutive windows
    % With 50% overlap: hop size = 512 samples = 64 ms
    % Higher overlap = better time resolution but more frames to process.

    params.freq_range = [300, 3000]; % Frequency range to analyze (Hz)
    % Most musical energy and distinctive features live in this range.
    % Below 300 Hz: rumble, room noise, hard to localize peaks.
    % Above 3000 Hz: less energy in compressed audio, more noise-sensitive.

    % === Constellation Map (Peak Detection) ===
    params.peak_neighborhood = [15, 15]; % [freq_bins, time_frames] for local max
    % Larger neighborhood = fewer, more prominent peaks.
    % Smaller = more peaks, potentially noisier but captures more detail.

    params.peak_threshold_dB = 8;  % Minimum dB above local mean
    % Higher threshold = only the strongest peaks survive.
    % Lower = more peaks, including potentially noise-related ones.
    % This directly affects constellation density.

    params.max_peaks_per_frame = 5; % Density control per time frame
    % Wang emphasizes uniform time-frequency coverage.
    % Too many peaks per frame = redundant hashes, slower search.
    % Too few = might miss important features.

    % === Fingerprint Hash Generation ===
    params.target_zone_t = [1, 100];   % Target zone: time range [min, max] in frames
    % The target zone is a rectangle AHEAD of the anchor point.
    % Min > 0 avoids trivially close pairs.
    % Max limits how far ahead we look — too large and the hash becomes
    % fragile because distant peaks are less likely to both survive.
    % At 64ms per frame: [2, 50] = roughly 128ms to 3.2 sec ahead.

    params.target_zone_f = [-80, 80]; % Target zone: freq range [min, max] in bins
    % Symmetric: we pair with peaks both above and below in frequency.
    % Wider range = more possible pairs = higher fan-out potential.

    params.fan_out = 10;            % Max pairings per anchor point
    % Wang's F parameter. Higher fan-out:
    %   + More hashes per peak = more chances to match
    %   + Better search speed (more specific hashes)
    %   - More storage space (proportional to F)
    %   - Hash survival probability ≈ p^2 instead of p (need both peaks)
    % The probability tradeoff: P(at least one hash survives per anchor)
    %   = p * [1 - (1-p)^F]  ≈  p  for F > 10 and p > 0.1

    params.freq_bits = 10;          % Bits allocated to each frequency in hash
    % 2^10 = 1024 possible frequency values.
    % Must accommodate your frequency bin count.

    params.dt_bits = 10;            % Bits for delta_t in hash
    % 2^10 = 1024 possible time offsets.
    % Total hash: freq_bits + freq_bits + dt_bits = 30 bits (fits in uint32).

    % === Search / Matching ===
    params.match_threshold = 5;     % Minimum histogram peak to declare a match
    % This is the minimum number of time-aligned matching hashes.
    % Too low = false positives. Too high = misses degraded audio.
    % Wang uses statistical significance testing; this is a simpler approach.
    % For a small database (< 50 tracks), 5 is reasonable.
    % For larger databases, increase to reduce false positives.

    % === Evaluation ===
    params.test_snr_values = [-6, -3, 0, 3, 6, 9, 12, 15]; % dB
    params.test_snippet_lengths = [3, 5, 10, 15]; % seconds
    params.test_trials_per_condition = 10; % Repetitions per test condition

end
