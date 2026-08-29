%% MAIN_IDENTIFY.m
%  Identify an audio snippet against the fingerprint database.
%
%  This script demonstrates the core use case: given a short audio clip
%  (possibly noisy), determine which track in the database it came from.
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
fprintf('Loaded database: %d tracks, %d hashes\n\n', db.n_tracks, db.total_hashes);

%% Create a test query
% In practice: record audio or load a snippet file.
% Here we extract a clip from a known track and optionally add noise.

audio_folder = '/Users/leonardodelima/Desktop/audio_tracks';
wav_files = dir(fullfile(audio_folder, '*.wav'));

if isempty(wav_files)
    error('No audio tracks found. Run main_build_database.m first.');
end

% Pick a random track to test
test_track_idx = randi(length(wav_files));
test_file = wav_files(test_track_idx).name;
fprintf('Testing with: %s (track %d)\n', test_file, test_track_idx);

% Read the full track
[full_audio, fs] = audioread(fullfile(audio_folder, test_file));
if size(full_audio, 2) > 1
    full_audio = mean(full_audio, 2);
end

total_duration = length(full_audio) / fs;

%% Extract a snippet from the middle of the track
snippet_duration = 10;  % seconds
start_time = max(0, (total_duration - snippet_duration) / 2);
start_sample = round(start_time * fs) + 1;
end_sample = min(start_sample + round(snippet_duration * fs) - 1, length(full_audio));

snippet = full_audio(start_sample:end_sample);
fprintf('Snippet: %.1f sec from %.1f sec into the track\n', ...
    length(snippet)/fs, start_time);

%% Optionally add noise
snr_dB = 6;  % Signal-to-noise ratio in dB (try different values!)
fprintf('Adding noise at SNR = %d dB\n', snr_dB);
noisy_snippet = add_noise(snippet, snr_dB);

%% Run identification
fprintf('\n');
result = search_database(noisy_snippet, fs, db, params);

%% Display results
fprintf('\n========================================\n');
fprintf('  IDENTIFICATION RESULT\n');
fprintf('========================================\n');
fprintf('  Query: %s (ground truth)\n', test_file);
fprintf('  Match: %s\n', result.track_name);
fprintf('  Score: %d matching time-aligned hashes\n', result.score);
fprintf('  Correct: %s\n', string(strcmp(test_file, result.track_name)));
fprintf('========================================\n');

% Show all track scores
fprintf('\nAll track scores:\n');
for i = 1:db.n_tracks
    marker = '';
    if i == test_track_idx
        marker = ' <-- TRUE';
    end
    if i == result.track_id
        marker = [marker, ' <-- MATCHED'];
    end
    fprintf('  %2d. %-30s  score = %d%s\n', ...
        i, db.track_names{i}, result.scores_all(i), marker);
end

%% Visualize
% Pipeline visualization of the noisy snippet
plot_fingerprint_analysis(noisy_snippet, fs, params, ...
    sprintf('Query: %s (SNR=%ddB)', test_file, snr_dB));
saveas(gcf, 'query_analysis.png');

% Scatterplot analysis (matching vs non-matching)
plot_match_scatterplot(result, db, length(noisy_snippet)/fs, params);
saveas(gcf, 'match_scatterplot.png');

fprintf('\nVisualization figures saved.\n');

%% Batch identification test — all tracks
fprintf('\n\n========================================\n');
fprintf('  BATCH IDENTIFICATION TEST\n');
fprintf('========================================\n');
fprintf('  Snippet length: %.0f sec | SNR: %d dB\n', snippet_duration, snr_dB);
fprintf('========================================\n\n');

n_correct = 0;
n_total = length(wav_files);
batch_results = cell(n_total, 3); % name, matched name, correct?

for k = 1:n_total
    % Load track
    test_file_k = wav_files(k).name;
    [audio_k, fs_k] = audioread(fullfile(audio_folder, test_file_k));
    if size(audio_k, 2) > 1
        audio_k = mean(audio_k, 2);
    end
    
    % Extract snippet from the middle
    dur_k = length(audio_k) / fs_k;
    start_k = max(0, (dur_k - snippet_duration) / 2);
    s1 = round(start_k * fs_k) + 1;
    s2 = min(s1 + round(snippet_duration * fs_k) - 1, length(audio_k));
    snip_k = audio_k(s1:s2);
    
    % Add noise
    noisy_k = add_noise(snip_k, snr_dB);
    
    % Identify (suppress internal prints if your search_database prints stuff)
    res_k = search_database(noisy_k, fs_k, db, params);
    
    % Check correctness
    is_correct = strcmp(test_file_k, res_k.track_name);
    if is_correct
        n_correct = n_correct + 1;
        status = 'OK';
    else
        status = 'MISS';
    end
    
    batch_results{k,1} = test_file_k;
    batch_results{k,2} = res_k.track_name;
    batch_results{k,3} = is_correct;
    
    fprintf('  %2d. %-35s -> %-35s  score=%3d  [%s]\n', ...
        k, test_file_k, res_k.track_name, res_k.score, status);
end

fprintf('\n========================================\n');
fprintf('  RESULT: %d / %d correct (%.1f%%)\n', ...
    n_correct, n_total, 100*n_correct/n_total);
fprintf('========================================\n');
