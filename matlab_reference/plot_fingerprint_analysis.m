function plot_fingerprint_analysis(audio, fs, params, title_str)
% PLOT_FINGERPRINT_ANALYSIS  Visualize the full fingerprinting pipeline.
%
%   plot_fingerprint_analysis(audio, fs, params, title_str)
%
%   Creates a 4-panel figure showing:
%   1. Spectrogram (time-frequency representation)
%   2. Constellation map (spectral peaks overlaid on spectrogram)
%   3. Constellation map alone (sparse peak coordinates)
%   4. Hash connections (anchor-target pairings)
%
%   These correspond to Wang's Figures 1A through 1D.

    if nargin < 4, title_str = 'Audio'; end

    % Ensure mono
    if size(audio, 2) > 1
        audio = mean(audio, 2);
    end

    % Resample if needed
    if fs ~= params.target_fs
        audio = resample(audio, params.target_fs, fs);
        fs = params.target_fs;
    end

    % Compute pipeline
    [S, f, t] = compute_spectrogram(audio, fs, params);
    [pf, pt] = find_peaks_constellation(S, f, t, params);
    [hashes, hash_times] = generate_fingerprints(pf, pt, params);

    figure('Name', title_str, 'Position', [100, 100, 1200, 800]);

    % --- Panel 1: Spectrogram ---
    subplot(2, 2, 1);
    imagesc(t, f, S);
    axis xy;
    colormap(jet);
    colorbar;
    xlabel('Time (s)');
    ylabel('Frequency (Hz)');
    title(sprintf('1A: Spectrogram — %s', title_str));

    % --- Panel 2: Constellation on Spectrogram ---
    subplot(2, 2, 2);
    imagesc(t, f, S);
    axis xy;
    colormap(jet);
    hold on;
    % Map peak indices to actual freq/time values
    peak_freqs_hz = f(pf);
    peak_times_s = t(pt);
    plot(peak_times_s, peak_freqs_hz, 'k.', 'MarkerSize', 4);
    xlabel('Time (s)');
    ylabel('Frequency (Hz)');
    title('1B: Peaks on Spectrogram');
    hold off;

    % --- Panel 3: Constellation Map Only ---
    subplot(2, 2, 3);
    plot(peak_times_s, peak_freqs_hz, 'k.', 'MarkerSize', 3);
    xlabel('Time (s)');
    ylabel('Frequency (Hz)');
    title(sprintf('Constellation Map (%d peaks)', length(pf)));
    xlim([min(t), max(t)]);
    ylim([min(f), max(f)]);
    grid on;

    % --- Panel 4: Hash Info ---
    subplot(2, 2, 4);
    % Show a bar chart of hashes per time bin
    time_bin_edges = linspace(min(t), max(t), 50);
    hash_time_seconds = t(min(hash_times, length(t)));
    histogram(hash_time_seconds, time_bin_edges, 'FaceColor', [0.2, 0.4, 0.8]);
    xlabel('Time (s)');
    ylabel('Hash Count');
    title(sprintf('Hash Density over Time (%d total hashes)', length(hashes)));
    grid on;

    sgtitle(title_str, 'FontSize', 14, 'FontWeight', 'bold');
end


function plot_match_scatterplot(result, db, query_duration)
% PLOT_MATCH_SCATTERPLOT  Visualize the matching scatterplot and histogram.
%
%   plot_match_scatterplot(result, db, query_duration)
%
%   Recreates Wang's Figures 2 and 3: scatterplots of (t_db, t_sample)
%   and histograms of delta_t for the best match and a non-match.
%
%   For a true match, the scatterplot shows points along a diagonal line
%   (because t_db = t_sample + offset). The histogram has a sharp peak.
%
%   For a non-match, points are scattered randomly with no diagonal pattern.
%   The histogram is flat (no clustering).

    if ~result.matched
        fprintf('No match found — cannot plot scatterplot.\n');
        return;
    end

    best_id = result.track_id;

    % Find a non-matching track for comparison
    non_match_id = 0;
    for i = 1:db.n_tracks
        if i ~= best_id && ~isempty(result.time_pairs{i})
            non_match_id = i;
            break;
        end
    end

    figure('Name', 'Match Analysis', 'Position', [100, 100, 1200, 600]);

    % --- Matching track scatterplot ---
    subplot(2, 2, 1);
    pairs = result.time_pairs{best_id};
    if ~isempty(pairs)
        plot(pairs(:, 1), pairs(:, 2), 'b.', 'MarkerSize', 6);
    end
    xlabel('Database time (frames)');
    ylabel('Sample time (frames)');
    title(sprintf('Match: %s (Score=%d)', db.track_names{best_id}, result.score));
    grid on;

    % --- Matching track delta_t histogram ---
    subplot(2, 2, 3);
    if ~isempty(pairs)
        delta_t = pairs(:, 1) - pairs(:, 2);
        histogram(delta_t, 'BinWidth', 1, 'FaceColor', [0.2, 0.6, 0.2]);
        xlabel('\delta t = t_{db} - t_{sample} (frames)');
        ylabel('Count');
        title('Histogram of \delta t (MATCH — sharp peak)');
        grid on;
    end

    % --- Non-matching track (if available) ---
    if non_match_id > 0
        subplot(2, 2, 2);
        pairs_nm = result.time_pairs{non_match_id};
        plot(pairs_nm(:, 1), pairs_nm(:, 2), 'r.', 'MarkerSize', 6);
        xlabel('Database time (frames)');
        ylabel('Sample time (frames)');
        title(sprintf('Non-match: %s (Score=%d)', ...
            db.track_names{non_match_id}, result.scores_all(non_match_id)));
        grid on;

        subplot(2, 2, 4);
        delta_t_nm = pairs_nm(:, 1) - pairs_nm(:, 2);
        histogram(delta_t_nm, 'BinWidth', 1, 'FaceColor', [0.8, 0.2, 0.2]);
        xlabel('\delta t = t_{db} - t_{sample} (frames)');
        ylabel('Count');
        title('Histogram of \delta t (NO MATCH — flat)');
        grid on;
    end

    sgtitle('Scatterplot Analysis (Wang Figs. 2-3)', 'FontSize', 14, 'FontWeight', 'bold');
end
