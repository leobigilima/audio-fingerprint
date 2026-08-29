function [hashes, hash_times] = generate_fingerprints(peaks_freq, peaks_time, params)
% GENERATE_FINGERPRINTS  Create combinatorial hashes from constellation map peaks.
%
%   [hashes, hash_times] = generate_fingerprints(peaks_freq, peaks_time, params)
%
%   This implements Wang's "Fast Combinatorial Hashing" (Section 2.2). The key
%   insight: individual peak coordinates have low entropy (~10 bits for a
%   1024-bin frequency axis). By pairing peaks, we get ~30 bits of information
%   per hash, giving ~1 million times better specificity.
%
%   HOW IT WORKS:
%   1. Each peak is treated as a potential "anchor point"
%   2. Each anchor has a "target zone" — a rectangular region ahead of it in time
%   3. The anchor is paired with each peak inside its target zone
%   4. Each pair produces a hash: [f_anchor, f_target, delta_t]
%   5. The hash is associated with the anchor's absolute time offset
%
%   Visually (from Wang's Figure 1C-1D):
%
%       Frequency
%       ^
%       |        x         x        <- target zone peaks
%       |   anchor ---->  [target zone]
%       |     x           x    x
%       +-------------------------> Time
%
%   Hash = [f1, f2, dt] where f1 = anchor freq, f2 = target freq,
%          dt = time(target) - time(anchor)
%
%   INPUTS:
%       peaks_freq - Frequency indices of constellation peaks
%       peaks_time - Time indices of constellation peaks
%       params     - Struct with fields:
%                      .target_zone_t  - [t_min, t_max] time offset range (in frames)
%                      .target_zone_f  - [f_min, f_max] freq offset range (in bins)
%                      .fan_out        - Max number of target points per anchor
%                      .freq_bits      - Number of bits for frequency (e.g., 10)
%                      .dt_bits        - Number of bits for delta_t (e.g., 10)
%
%   OUTPUTS:
%       hashes     - Nx1 vector of 32-bit unsigned integer hash values
%       hash_times - Nx1 vector of anchor point time indices

    n_peaks = length(peaks_freq);

    % Sort peaks by time for efficient target zone searching
    [peaks_time, sort_idx] = sort(peaks_time);
    peaks_freq = peaks_freq(sort_idx);

    % Pre-allocate (oversize, we'll trim later)
    max_hashes = n_peaks * params.fan_out;
    hashes = zeros(max_hashes, 1, 'uint32');
    hash_times = zeros(max_hashes, 1);
    hash_count = 0;

    % Bit masks for packing into 32-bit hash
    % Hash layout: [f1 (freq_bits) | f2 (freq_bits) | dt (dt_bits)]
    % Example with 10-bit each: f1 uses bits 20-29, f2 uses bits 10-19, dt uses bits 0-9
    freq_mask = uint32(2^params.freq_bits - 1);  % e.g., 0x3FF for 10 bits
    dt_mask   = uint32(2^params.dt_bits - 1);

    for i = 1:n_peaks
        anchor_f = peaks_freq(i);
        anchor_t = peaks_time(i);

        % Find peaks within the target zone
        % Target zone is AHEAD in time (causal) and within a frequency band
        fan_count = 0;

        for j = (i+1):n_peaks
            target_t = peaks_time(j);
            target_f = peaks_freq(j);

            % Time offset from anchor to target
            dt = target_t - anchor_t;

            % Check if target is within the time window
            if dt < params.target_zone_t(1)
                continue;  % Too close in time
            end
            if dt > params.target_zone_t(2)
                break;  % Past the target zone (peaks are sorted by time)
            end

            % Check frequency range
            df = target_f - anchor_f;
            if df < params.target_zone_f(1) || df > params.target_zone_f(2)
                continue;  % Outside frequency range of target zone
            end

            % --- Pack the hash into a 32-bit integer ---
            % Clamp values to their bit ranges
            f1_val = uint32(min(anchor_f, double(freq_mask)));
            f2_val = uint32(min(target_f, double(freq_mask)));
            dt_val = uint32(min(dt, double(dt_mask)));

            % Combine: hash = (f1 << (freq_bits + dt_bits)) | (f2 << dt_bits) | dt
            hash_val = bitor(bitor( ...
                bitshift(f1_val, params.freq_bits + params.dt_bits), ...
                bitshift(f2_val, params.dt_bits)), ...
                dt_val);

            hash_count = hash_count + 1;
            hashes(hash_count) = hash_val;
            hash_times(hash_count) = anchor_t;

            fan_count = fan_count + 1;
            if fan_count >= params.fan_out
                break;  % Limit combinatorial explosion
            end
        end
    end

    % Trim to actual count
    hashes = hashes(1:hash_count);
    hash_times = hash_times(1:hash_count);

    fprintf('  Generated %d fingerprint hashes from %d peaks (avg fan-out: %.1f)\n', ...
        hash_count, n_peaks, hash_count / max(n_peaks, 1));
end
