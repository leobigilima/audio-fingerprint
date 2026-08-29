function db = build_database(audio_folder, params)
% BUILD_DATABASE  Construct a fingerprint database from a folder of audio files.
%
%   db = build_database(audio_folder, params)
%
%   Processes each audio file in the folder through the full pipeline:
%   audio -> spectrogram -> constellation map -> fingerprint hashes -> database
%
%   The database is a struct containing:
%     .hash_table   - containers.Map mapping hash values to lists of (track_id, time)
%     .track_names  - Cell array of track filenames
%     .params       - Parameters used (for reproducibility)
%
%   INPUTS:
%       audio_folder - Path to folder containing .wav audio files
%       params       - Parameter struct (see get_default_params.m)
%
%   OUTPUTS:
%       db - Database struct

    % Find all .wav files in the folder
    wav_files = dir(fullfile(audio_folder, '*.wav'));

    if isempty(wav_files)
        error('No .wav files found in: %s', audio_folder);
    end

    fprintf('=== Building Fingerprint Database ===\n');
    fprintf('Found %d audio files in: %s\n\n', length(wav_files), audio_folder);

    % Initialize database
    % Using containers.Map for fast hash lookups (like a hash table / dictionary)
    % Key: hash value (as string), Value: Nx2 matrix of [track_id, time_offset]
    hash_table = containers.Map('KeyType', 'char', 'ValueType', 'any');
    track_names = cell(length(wav_files), 1);
    total_hashes = 0;

    for i = 1:length(wav_files)
        fname = wav_files(i).name;
        fpath = fullfile(audio_folder, fname);
        track_names{i} = fname;

        fprintf('Processing track %d/%d: %s\n', i, length(wav_files), fname);

        % Step 1: Read audio
        [audio, fs] = audioread(fpath);
        fprintf('  Audio: %.1f sec, fs=%d Hz\n', length(audio)/fs, fs);

        % Resample to target rate if necessary
        if fs ~= params.target_fs
            audio = resample(audio, params.target_fs, fs);
            fs = params.target_fs;
            fprintf('  Resampled to %d Hz\n', fs);
        end

        % Step 2: Compute spectrogram
        [S, f, t] = compute_spectrogram(audio, fs, params);

        % Step 3: Find constellation peaks
        [pf, pt] = find_peaks_constellation(S, f, t, params);

        % Step 4: Generate fingerprint hashes
        [hashes, hash_times] = generate_fingerprints(pf, pt, params);

        % Step 5: Insert into database
        for j = 1:length(hashes)
            key = num2str(hashes(j));  % Use string key for containers.Map
            entry = [i, hash_times(j)];  % [track_id, time_offset]

            if isKey(hash_table, key)
                hash_table(key) = [hash_table(key); entry];
            else
                hash_table(key) = entry;
            end
        end

        total_hashes = total_hashes + length(hashes);
        fprintf('  Added %d hashes to database\n\n', length(hashes));
    end

    % Package into struct
    db.hash_table = hash_table;
    db.track_names = track_names;
    db.params = params;
    db.total_hashes = total_hashes;
    db.n_tracks = length(wav_files);

    fprintf('=== Database Complete ===\n');
    fprintf('Tracks: %d | Total hashes: %d | Unique hashes: %d\n', ...
        db.n_tracks, total_hashes, length(hash_table));
end
