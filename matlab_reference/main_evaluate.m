%% MAIN_EVALUATE.m
%  Systematic evaluation of the fingerprinting system.
%
%  This script runs experiments to measure:
%    1. Recognition rate vs. SNR (noise robustness)
%    2. Recognition rate vs. snippet length
%    3. Combined analysis (SNR x snippet length)
%
%  These experiments replicate Wang (2003) Figure 4, which shows recognition
%  rate as a function of SNR for different snippet durations.
%
%  Results are saved as publication-quality figures for the project report.
%
%  EE 30025 — Multimedia Signals and Systems
%  Shazam-Style Audio Fingerprinting Project

clear; clc; close all;

%% Load database
db_path = 'fingerprint_db.mat';
if ~exist(db_path, 'file')
    error('Database not found. Run main_build_database.m first.');
end
load(db_path, 'db', 'params');
fprintf('Loaded database: %d tracks, %d total hashes\n\n', db.n_tracks, db.total_hashes);

%% Experiment Configuration
snr_values = params.test_snr_values;        % [-6, -3, 0, 3, 6, 9, 12, 15] dB
snippet_lengths = params.test_snippet_lengths; % [3, 5, 10, 15] seconds
n_trials = params.test_trials_per_condition;   % Trials per condition

audio_folder = '/Users/leonardodelima/Desktop/audio_tracks';
wav_files = dir(fullfile(audio_folder, '*.wav'));
n_tracks = length(wav_files);

fprintf('=== Evaluation Configuration ===\n');
fprintf('SNR values: %s dB\n', mat2str(snr_values));
fprintf('Snippet lengths: %s sec\n', mat2str(snippet_lengths));
fprintf('Trials per condition: %d\n', n_trials);
fprintf('Total experiments: %d\n\n', length(snr_values) * length(snippet_lengths) * n_trials);

%% Pre-load all audio tracks
audio_folder = '/Users/leonardodelima/Desktop/audio_tracks';
all_audio = cell(n_tracks, 1);
all_fs = zeros(n_tracks, 1);
for i = 1:n_tracks
    [all_audio{i}, all_fs(i)] = audioread(fullfile(audio_folder, wav_files(i).name));
    if size(all_audio{i}, 2) > 1
        all_audio{i} = mean(all_audio{i}, 2);
    end
end
fprintf('All tracks loaded.\n\n');

%% Run experiments
% Results matrix: accuracy(snr_idx, snippet_idx)
accuracy_matrix = zeros(length(snr_values), length(snippet_lengths));
score_matrix = zeros(length(snr_values), length(snippet_lengths));

total_exp = length(snr_values) * length(snippet_lengths);
exp_count = 0;

for si = 1:length(snr_values)
    snr = snr_values(si);

    for li = 1:length(snippet_lengths)
        snip_len = snippet_lengths(li);
        exp_count = exp_count + 1;
        correct = 0;
        total_score = 0;

        fprintf('Experiment %d/%d: SNR=%d dB, Snippet=%.0f sec\n', ...
            exp_count, total_exp, snr, snip_len);

        for trial = 1:n_trials
            % Pick a random track
            track_idx = randi(n_tracks);
            audio = all_audio{track_idx};
            fs = all_fs(track_idx);

            % Resample if needed
            if fs ~= params.target_fs
                audio = resample(audio, params.target_fs, fs);
                fs = params.target_fs;
            end

            total_dur = length(audio) / fs;

            % Skip if track is shorter than snippet
            if total_dur < snip_len + 1
                fprintf('  Warning: Track %d too short (%.1fs), skipping.\n', ...
                    track_idx, total_dur);
                continue;
            end

            % Extract snippet from a random position
            max_start = total_dur - snip_len;
            start_time = rand() * max_start;
            start_samp = round(start_time * fs) + 1;
            end_samp = start_samp + round(snip_len * fs) - 1;
            end_samp = min(end_samp, length(audio));
            snippet = audio(start_samp:end_samp);

            % Add noise
            noisy_snippet = add_noise(snippet, snr);

            % Search
            try
                result = search_database(noisy_snippet, fs, db, params);

                if result.matched && result.track_id == track_idx
                    correct = correct + 1;
                end
                total_score = total_score + result.score;
            catch ME
                fprintf('  Error on trial %d: %s\n', trial, ME.message);
            end
        end

        accuracy_matrix(si, li) = correct / n_trials * 100;
        score_matrix(si, li) = total_score / n_trials;

        fprintf('  Accuracy: %.1f%% (%d/%d correct), Avg score: %.1f\n\n', ...
            accuracy_matrix(si, li), correct, n_trials, score_matrix(si, li));
    end
end

%% Save raw results
save('evaluation_results.mat', 'accuracy_matrix', 'score_matrix', ...
    'snr_values', 'snippet_lengths', 'n_trials', 'params');
fprintf('Results saved to evaluation_results.mat\n\n');

%% Plot 1: Recognition Rate vs SNR (Wang Figure 4 style)
figure('Name', 'Recognition vs SNR', 'Position', [100, 100, 800, 500]);

colors = lines(length(snippet_lengths));
markers = {'o-', 's-', 'd-', '^-'};

for li = 1:length(snippet_lengths)
    plot(snr_values, accuracy_matrix(:, li), markers{li}, ...
        'Color', colors(li, :), 'LineWidth', 2, 'MarkerSize', 8, ...
        'MarkerFaceColor', colors(li, :));
    hold on;
end

xlabel('Signal-to-Noise Ratio (dB)', 'FontSize', 12);
ylabel('Recognition Rate (%)', 'FontSize', 12);
title('Audio Fingerprint Recognition Rate vs. Additive Noise', 'FontSize', 14);
legend(arrayfun(@(x) sprintf('%d sec', x), snippet_lengths, 'UniformOutput', false), ...
    'Location', 'southeast', 'FontSize', 11);
grid on;
ylim([0, 105]);
set(gca, 'FontSize', 11);

saveas(gcf, 'eval_recognition_vs_snr.png');
saveas(gcf, 'eval_recognition_vs_snr.fig');
fprintf('Figure saved: eval_recognition_vs_snr.png\n');

%% Plot 2: Recognition Rate vs Snippet Length
figure('Name', 'Recognition vs Length', 'Position', [100, 100, 800, 500]);

for si = 1:length(snr_values)
    plot(snippet_lengths, accuracy_matrix(si, :), 'o-', ...
        'LineWidth', 1.5, 'MarkerSize', 6);
    hold on;
end

xlabel('Snippet Length (seconds)', 'FontSize', 12);
ylabel('Recognition Rate (%)', 'FontSize', 12);
title('Recognition Rate vs. Snippet Duration', 'FontSize', 14);
legend(arrayfun(@(x) sprintf('SNR = %d dB', x), snr_values, 'UniformOutput', false), ...
    'Location', 'southeast', 'FontSize', 10);
grid on;
ylim([0, 105]);
set(gca, 'FontSize', 11);

saveas(gcf, 'eval_recognition_vs_length.png');
saveas(gcf, 'eval_recognition_vs_length.fig');
fprintf('Figure saved: eval_recognition_vs_length.png\n');

%% Plot 3: Heatmap of accuracy
figure('Name', 'Accuracy Heatmap', 'Position', [100, 100, 700, 500]);

imagesc(snippet_lengths, snr_values, accuracy_matrix);
colorbar;
colormap(flipud(hot));
caxis([0, 100]);

xlabel('Snippet Length (seconds)', 'FontSize', 12);
ylabel('SNR (dB)', 'FontSize', 12);
title('Recognition Accuracy Heatmap (%)', 'FontSize', 14);
set(gca, 'YDir', 'normal', 'FontSize', 11);

% Add text labels to cells
for si = 1:length(snr_values)
    for li = 1:length(snippet_lengths)
        text(snippet_lengths(li), snr_values(si), ...
            sprintf('%.0f%%', accuracy_matrix(si, li)), ...
            'HorizontalAlignment', 'center', 'FontSize', 10, ...
            'Color', 'k', 'FontWeight', 'bold');
    end
end

saveas(gcf, 'eval_accuracy_heatmap.png');
saveas(gcf, 'eval_accuracy_heatmap.fig');
fprintf('Figure saved: eval_accuracy_heatmap.png\n');

%% Print summary table
fprintf('\n=== RESULTS SUMMARY ===\n');
fprintf('Recognition Accuracy (%%) — Rows: SNR (dB), Columns: Snippet Length (sec)\n\n');

fprintf('%8s', 'SNR\\Len');
for li = 1:length(snippet_lengths)
    fprintf('%8d', snippet_lengths(li));
end
fprintf('\n');
fprintf('%s\n', repmat('-', 1, 8 + 8*length(snippet_lengths)));

for si = 1:length(snr_values)
    fprintf('%6d dB', snr_values(si));
    for li = 1:length(snippet_lengths)
        fprintf('%7.1f%%', accuracy_matrix(si, li));
    end
    fprintf('\n');
end

fprintf('\n=== Evaluation Complete ===\n');
