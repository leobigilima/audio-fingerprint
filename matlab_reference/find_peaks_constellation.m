function [peaks_freq, peaks_time] = find_peaks_constellation(S, f, t, params)
% FIND_PEAKS_CONSTELLATION  Extract spectral peaks to form a constellation map.
%
%   [peaks_freq, peaks_time] = find_peaks_constellation(S, f, t, params)
%
%   This is the heart of the Shazam algorithm's robustness. Instead of using
%   the entire spectrogram, we reduce it to a sparse set of peak coordinates.
%   These peaks survive noise, compression, and distortion far better than
%   raw spectral values.
%
%   A peak is defined as a time-frequency point with higher energy than all
%   its neighbors in a local region. This is analogous to finding mountain
%   tops on a topographic map — only the highest points in each neighborhood
%   are kept.
%
%   Wang (2003) calls these sparse coordinate lists "constellation maps"
%   because the scatter plots of peaks resemble a star field.
%
%   INPUTS:
%       S      - Power spectrogram in dB (freq x time)
%       f      - Frequency axis (Hz)
%       t      - Time axis (seconds)
%       params - Struct with fields:
%                  .peak_neighborhood - [freq_bins, time_bins] neighborhood size
%                  .peak_threshold_dB - Minimum dB above local mean to qualify
%                  .max_peaks_per_frame - Max peaks per time frame (density control)
%
%   OUTPUTS:
%       peaks_freq - Frequency indices of detected peaks (1-indexed into f)
%       peaks_time - Time indices of detected peaks (1-indexed into t)
%
%   Why peaks? As Wang explains, a peak in the spectrum remains a peak even
%   after filtering (e.g., EQ changes, codec compression). The amplitude may
%   change, but the *location* of the peak is preserved. By discarding
%   amplitude and keeping only peak coordinates, we gain insensitivity to
%   volume changes, equalization, and mild distortion.

    [n_freq, n_time] = size(S);
    hood_f = params.peak_neighborhood(1);  % frequency neighborhood half-width
    hood_t = params.peak_neighborhood(2);  % time neighborhood half-width

    peaks_freq = [];
    peaks_time = [];

    % --- Method: Local maximum detection with neighborhood comparison ---
    % For each point, check if it's the maximum within its local rectangle.
    % This is equivalent to a 2D morphological dilation followed by comparison.

    % Use imdilate for efficient local max detection if Image Processing Toolbox
    % is available; otherwise fall back to loop-based approach.
    try
        % Structuring element defines the neighborhood shape
        se = ones(2*hood_f + 1, 2*hood_t + 1);
        S_dilated = imdilate(S, se);
        is_local_max = (S == S_dilated);
    catch
        % Fallback: manual local max detection
        is_local_max = false(n_freq, n_time);
        for ti = 1:n_time
            for fi = 1:n_freq
                % Define neighborhood bounds (clamped to matrix edges)
                f_lo = max(1, fi - hood_f);
                f_hi = min(n_freq, fi + hood_f);
                t_lo = max(1, ti - hood_t);
                t_hi = min(n_time, ti + hood_t);

                neighborhood = S(f_lo:f_hi, t_lo:t_hi);
                if S(fi, ti) == max(neighborhood(:))
                    is_local_max(fi, ti) = true;
                end
            end
        end
    end

    % --- Apply threshold: peak must be sufficiently above local mean ---
    % This eliminates weak peaks in quiet regions that are likely noise.
    % Think of it as requiring a mountain to be tall relative to its plateau,
    % not just the tallest point in a flat desert.
    for ti = 1:n_time
        for fi = 1:n_freq
            if is_local_max(fi, ti)
                f_lo = max(1, fi - hood_f);
                f_hi = min(n_freq, fi + hood_f);
                t_lo = max(1, ti - hood_t);
                t_hi = min(n_time, ti + hood_t);

                local_mean = mean(S(f_lo:f_hi, t_lo:t_hi), 'all');
                if S(fi, ti) - local_mean < params.peak_threshold_dB
                    is_local_max(fi, ti) = false;
                end
            end
        end
    end

    % --- Density control: limit peaks per time frame ---
    % Wang emphasizes uniform coverage across the time-frequency plane.
    % Too many peaks in one region wastes computation; too few causes misses.
    for ti = 1:n_time
        col_peaks = find(is_local_max(:, ti));
        if length(col_peaks) > params.max_peaks_per_frame
            % Keep only the strongest peaks in this time frame
            [~, sort_idx] = sort(S(col_peaks, ti), 'descend');
            keep = col_peaks(sort_idx(1:params.max_peaks_per_frame));
            is_local_max(:, ti) = false;
            is_local_max(keep, ti) = true;
        end
    end

    % Collect peak coordinates
    [peaks_freq, peaks_time] = find(is_local_max);

    fprintf('  Constellation map: %d peaks extracted from %dx%d spectrogram\n', ...
        length(peaks_freq), n_freq, n_time);
end
