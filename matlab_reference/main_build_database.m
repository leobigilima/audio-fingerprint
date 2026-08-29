%% MAIN_BUILD_DATABASE.m
%  Build a fingerprint database from a folder of .wav audio files.
%
%  USAGE:
%    1. Place your .wav audio files in a folder (e.g., './audio_tracks/')
%    2. Run this script
%    3. The database is saved to 'fingerprint_db.mat'
%
%  For this project, you'll want 10-20 tracks to demonstrate the system.
%  You can use any .wav files — music clips, recordings, etc.
%
%  EE 30025 — Multimedia Signals and Systems
%  Shazam-Style Audio Fingerprinting Project

clear; clc; close all;

%% Configuration
audio_folder = '/Users/leonardodelima/Desktop/audio_tracks';
db_save_path = 'fingerprint_db.mat';

% Load default parameters (see get_default_params.m for documentation)
params = get_default_params();

% Optional: override specific parameters for experimentation
% params.fan_out = 15;
% params.peak_threshold_dB = 8;

%% Create audio folder if it doesn't exist
if ~exist(audio_folder, 'dir')
    mkdir(audio_folder);
    fprintf('Created folder: %s\n', audio_folder);
    fprintf('Please add .wav files to this folder and re-run.\n');

    % Generate some synthetic test tones for demonstration
    fprintf('\nGenerating synthetic test tracks for demonstration...\n');
    generate_test_tracks(audio_folder, params.target_fs);
    fprintf('Generated test tracks. Re-running...\n\n');
end

%% Build the database
tic;
db = build_database(audio_folder, params);
elapsed = toc;

fprintf('\nDatabase built in %.2f seconds\n', elapsed);

%% Save database
save(db_save_path, 'db', 'params');
fprintf('Database saved to: %s\n', db_save_path);

%% Visualize one track as example
wav_files = dir(fullfile(audio_folder, '*.wav'));
if ~isempty(wav_files)
    [audio, fs] = audioread(fullfile(audio_folder, wav_files(1).name));
    plot_fingerprint_analysis(audio, fs, params, wav_files(1).name);
    saveas(gcf, 'pipeline_visualization.png');
    fprintf('Pipeline visualization saved.\n');
end

fprintf('\n=== Next Steps ===\n');
fprintf('Run main_identify.m to test identification of audio snippets.\n');
fprintf('Run main_evaluate.m to run noise and snippet length experiments.\n');


%% Helper: Generate synthetic test tracks
function generate_test_tracks(folder, fs)
% Generate simple synthetic audio tracks for testing.
% In practice, you'd use real music .wav files.
% These tracks use different combinations of tones to be distinguishable.

    duration = 30;  % seconds per track
    t = (0:1/fs:duration - 1/fs)';

    tracks = {
        'track_01_jazz.wav',    [440, 554, 659, 880];    % A major chord + octave
        'track_02_rock.wav',    [329, 415, 493, 659];    % E major chord
        'track_03_pop.wav',     [261, 329, 392, 523];    % C major chord
        'track_04_blues.wav',   [293, 369, 440, 587];    % D major chord
        'track_05_folk.wav',    [349, 440, 523, 698];    % F major chord
        'track_06_classical.wav',[392, 493, 587, 784];   % G major chord
        'track_07_electronic.wav',[466, 554, 698, 932];  % Bb major chord
        'track_08_ambient.wav', [277, 349, 415, 554];    % Db major chord
    };

    for i = 1:size(tracks, 1)
        fname = tracks{i, 1};
        freqs = tracks{i, 2};

        % Create a multi-tone signal with some variation over time
        audio = zeros(size(t));
        for fi = 1:length(freqs)
            % Add vibrato (slight frequency modulation) for realism
            vibrato = 1 + 0.02 * sin(2*pi*(3+fi)*t);
            % Add amplitude envelope that varies over time
            envelope = 0.5 + 0.5 * sin(2*pi*0.1*fi*t);
            audio = audio + envelope .* sin(2*pi*freqs(fi)*vibrato.*t);
        end

        % Add some rhythmic amplitude modulation
        rhythm = 0.7 + 0.3 * sin(2*pi*2*t) .* sin(2*pi*0.5*t);
        audio = audio .* rhythm;

        % Normalize to [-0.9, 0.9]
        audio = 0.9 * audio / max(abs(audio));

        audiowrite(fullfile(folder, fname), audio, fs);
        fprintf('  Created: %s (%.1f sec, %d tones)\n', fname, duration, length(freqs));
    end
end
