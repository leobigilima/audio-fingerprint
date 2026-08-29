function plot_match_scatterplot(result, db, snippet_duration, params)
%% PLOT_MATCH_SCATTERPLOT.m
%  Reproduces Wang (2003) Fig. 3 style visualization:
%    Top:    Scatterplot of (t_sample, t_database) for all matched hashes
%    Bottom: Histogram of delta_t = t_database - t_sample
%
%  A correct match shows a DIAGONAL LINE in the scatterplot and a SHARP
%  PEAK in the delta_t histogram. Random false matches show scattered
%  points and a flat histogram.
%
%  Inputs:
%    result           - struct returned by search_database
%    db               - fingerprint database struct
%    snippet_duration - length of query snippet in seconds
%    params           - parameter struct (needed for frame->seconds conversion)

%% Unpack time pairs from the matched track
matched_pairs = result.time_pairs{result.track_id};  % Mx2 matrix: [t_db, t_sample]

if isempty(matched_pairs)
    warning('No time pairs found in result struct. Cannot plot scatterplot.');
    return;
end

t_db     = matched_pairs(:, 1);
t_sample = matched_pairs(:, 2);

% Convert frame indices to seconds
frame_duration = params.window_size * (1 - params.overlap_ratio) / params.target_fs;
t_db_sec     = t_db     * frame_duration;
t_sample_sec = t_sample * frame_duration;
delta_t_sec  = t_db_sec - t_sample_sec;

%% Plot
figure('Name', 'Match Scatterplot (Wang Fig. 3 style)', ...
       'Position', [100 100 700 600]);

% --- Top: Scatterplot ---
subplot(2,1,1);
scatter(t_db_sec, t_sample_sec, 60, 'o', ...
    'MarkerEdgeColor', [0.1 0.3 0.7], ...
    'MarkerFaceColor', [0.4 0.6 0.9], ...
    'LineWidth', 1.2);

hold on;
offset_est = median(delta_t_sec);
t_range = linspace(0, max(t_db_sec) * 1.1, 100);
plot(t_range, t_range - offset_est, 'r--', 'LineWidth', 1.5);

xlabel('Database soundfile time (s)');
ylabel('Sample soundfile time (s)');
title(sprintf('Scatterplot of matching hash locations: %s', result.track_name), ...
    'Interpreter', 'none');
legend('Matched pairs', sprintf('Ideal diagonal (\\Deltat = %.1fs)', offset_est), ...
    'Location', 'northwest');
grid on;
xlim([0, max(t_db_sec) * 1.15]);
ylim([0, snippet_duration * 1.15]);

% --- Bottom: Delta_t histogram ---
subplot(2,1,2);
bin_edges = (floor(min(delta_t_sec))-1) : 1 : (ceil(max(delta_t_sec))+1);
histogram(delta_t_sec, bin_edges, ...
    'FaceColor', [0.2 0.5 0.8], ...
    'EdgeColor', 'white');

hold on;
[peak_count, peak_bin] = max(histcounts(delta_t_sec, bin_edges));
peak_center = (bin_edges(peak_bin) + bin_edges(peak_bin+1)) / 2;
xline(peak_center, 'r--', 'LineWidth', 2, ...
    'Label', sprintf('Peak: \\Deltat=%.1fs (score=%d)', peak_center, peak_count));

xlabel('Offset \Deltat = t_{database} - t_{sample}  (s)');
ylabel('Hash count');
title('Histogram of \Deltat values — peak confirms match');
grid on;

sgtitle(sprintf('Wang (2003) Fig. 3 — Matched: %s', result.track_name), ...
    'Interpreter', 'none', 'FontWeight', 'bold');

end
