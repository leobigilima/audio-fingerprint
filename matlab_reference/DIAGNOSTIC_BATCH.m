%% DIAGNOSTIC_BATCH.m
%  Test every track under clean and mild conditions to find weak spots.
%  No graphs — just a results table.
clear; clc; close all;

%% Load database
load('fingerprint_db.mat', 'db', 'params');
fprintf('Database: %d tracks, %d hashes\n\n', db.n_tracks, db.total_hashes);

audio_folder = '/Users/leonardodelima/Desktop/audio_tracks';
wav_files = dir(fullfile(audio_folder, '*.wav'));
n_tracks = length(wav_files);

snippet_duration = 10; % seconds

% Test conditions: no noise, then a few SNR levels
test_conditions = [Inf, 20, 12, 6]; % Inf = no noise added

%% Run tests
% Results matrix: rows = tracks, cols = conditions
scores = zeros(n_tracks, length(test_conditions));
correct = false(n_tracks, length(test_conditions));

for k = 1:n_tracks
    % Load track
    [audio_k, fs_k] = audioread(fullfile(audio_folder, wav_files(k).name));
    if size(audio_k, 2) > 1
        audio_k = mean(audio_k, 2);
    end
    
    % Extract snippet from middle
    dur_k = length(audio_k) / fs_k;
    start_k = max(0, (dur_k - snippet_duration) / 2);
    s1 = round(start_k * fs_k) + 1;
    s2 = min(s1 + round(snippet_duration * fs_k) - 1, length(audio_k));
    snip_k = audio_k(s1:s2);
    
    for c = 1:length(test_conditions)
        snr = test_conditions(c);
        if isinf(snr)
            test_snip = snip_k; % clean — no noise
        else
            test_snip = add_noise(snip_k, snr);
        end
        
        res = search_database(test_snip, fs_k, db, params);
        scores(k, c) = res.score;
        correct(k, c) = strcmp(wav_files(k).name, res.track_name);
    end
end

%% Print results table
fprintf('\n====================================================================\n');
fprintf('  DIAGNOSTIC RESULTS — %d sec snippets\n', snippet_duration);
fprintf('====================================================================\n');

% Header
fprintf('  %-45s', 'Track');
for c = 1:length(test_conditions)
    if isinf(test_conditions(c))
        fprintf(' | %8s', 'Clean');
    else
        fprintf(' | %5ddB', test_conditions(c));
    end
end
fprintf('\n');
fprintf('  %s', repmat('-', 1, 45));
for c = 1:length(test_conditions)
    fprintf('-+--------');
end
fprintf('\n');

% Data rows
for k = 1:n_tracks
    name = wav_files(k).name;
    if length(name) > 43
        name = [name(1:40) '...'];
    end
    fprintf('  %-45s', name);
    for c = 1:length(test_conditions)
        if correct(k, c)
            fprintf(' | %4d OK', scores(k, c));
        else
            fprintf(' | %4d XX', scores(k, c));
        end
    end
    fprintf('\n');
end

% Summary row
fprintf('  %s', repmat('-', 1, 45));
for c = 1:length(test_conditions)
    fprintf('-+--------');
end
fprintf('\n');
fprintf('  %-45s', 'TOTAL CORRECT');
for c = 1:length(test_conditions)
    fprintf(' | %4d/%2d', sum(correct(:,c)), n_tracks);
end
fprintf('\n');