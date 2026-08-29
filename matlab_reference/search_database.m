function result = search_database(query_audio, fs, db, params)
% SEARCH_DATABASE  Identify a query audio snippet against the fingerprint database.
%
%   result = search_database(query_audio, fs, db, params)
%
%   This implements Wang's Section 2.3: "Searching and Scoring."
%
%   THE MATCHING ALGORITHM:
%   1. Fingerprint the query snippet (same pipeline as database construction)
%   2. For each query hash, look up matching hashes in the database
%   3. For each match, record the time pair: (t_database, t_sample)
%   4. Group time pairs by track ID
%   5. For each track, compute delta_t = t_database - t_sample
%   6. Histogram the delta_t values — a peak means time-aligned matches
%   7. The track with the tallest histogram peak is the match
%
%   WHY THIS WORKS:
%   If two audio segments are the same, matching features occur at the same
%   *relative* time offsets. So t_db = t_sample + offset, meaning
%   delta_t = t_db - t_sample = constant for all matching features.
%   A histogram peak at some delta_t value means many features align
%   at that time offset — strong evidence of a match.
%
%   For a non-matching track, the few coincidental hash collisions will
%   have random delta_t values with no clustering.
%
%   INPUTS:
%       query_audio - Audio signal to identify (1D)
%       fs          - Sample rate of query
%       db          - Database struct from build_database()
%       params      - Parameter struct
%
%   OUTPUTS:
%       result - Struct with fields:
%                  .matched       - true/false
%                  .track_id      - ID of best matching track (0 if no match)
%                  .track_name    - Name of matched track
%                  .score         - Number of time-aligned matching hashes
%                  .scores_all    - Scores for all tracks
%                  .time_pairs    - Cell array of time pairs per track (for plotting)

    fprintf('--- Searching Database ---\n');

    % Resample if needed
    if fs ~= params.target_fs
        query_audio = resample(query_audio, params.target_fs, fs);
        fs = params.target_fs;
    end

    % Fingerprint the query
    [S, f, t] = compute_spectrogram(query_audio, fs, params);
    [pf, pt] = find_peaks_constellation(S, f, t, params);
    [q_hashes, q_times] = generate_fingerprints(pf, pt, params);

    fprintf('  Query: %d hashes generated\n', length(q_hashes));

    % --- Phase 1: Collect time pairs per track ---
    % time_pairs{track_id} will be an Mx2 matrix: [t_database, t_sample]
    time_pairs = cell(db.n_tracks, 1);
    match_count = 0;

    for i = 1:length(q_hashes)
        key = num2str(q_hashes(i));

        if isKey(db.hash_table, key)
            entries = db.hash_table(key);  % Nx2: [track_id, t_db]

            for j = 1:size(entries, 1)
                track_id = entries(j, 1);
                t_db = entries(j, 2);
                t_sample = q_times(i);

                time_pairs{track_id} = [time_pairs{track_id}; t_db, t_sample];
                match_count = match_count + 1;
            end
        end
    end

    fprintf('  Found %d total hash matches across %d tracks\n', ...
        match_count, sum(~cellfun(@isempty, time_pairs)));

    % --- Phase 2: Score each track via delta_t histogram ---
    %
    % For matching tracks: delta_t = t_db - t_sample = constant (the offset)
    % So we histogram delta_t and look for a peak.
    %
    % Wang notes this runs in O(N*log(N)) time where N is the number of
    % time pairs — just sort the delta_t values and scan for clusters.

    scores = zeros(db.n_tracks, 1);

    for track_id = 1:db.n_tracks
        if isempty(time_pairs{track_id})
            continue;
        end

        pairs = time_pairs{track_id};
        delta_t = pairs(:, 1) - pairs(:, 2);  % t_db - t_sample

        % Histogram with 1-frame bin width
        if isempty(delta_t)
            continue;
        end

        % Sort and find the largest cluster
        delta_t_sorted = sort(delta_t);

        % Bin width of 1 time frame
        bin_edges = (min(delta_t_sorted) - 0.5) : 1 : (max(delta_t_sorted) + 0.5);
        if length(bin_edges) < 2
            bin_edges = [delta_t_sorted(1) - 0.5, delta_t_sorted(1) + 0.5];
        end
        counts = histcounts(delta_t_sorted, bin_edges);
        scores(track_id) = max(counts);
    end

    % --- Phase 3: Determine match ---
    [best_score, best_track] = max(scores);

    % A simple threshold: match if best score is significantly above noise floor
    % Wang uses statistical significance; we use a practical threshold here.
    if best_score >= params.match_threshold
        matched = true;
    else
        matched = false;
        best_track = 0;
    end

    % Package results
    result.matched = matched;
    result.track_id = best_track;
    if matched
        result.track_name = db.track_names{best_track};
    else
        result.track_name = 'NO MATCH';
    end
    result.score = best_score;
    result.scores_all = scores;
    result.time_pairs = time_pairs;
    result.query_hashes = length(q_hashes);

    fprintf('  Best match: Track %d (%s) with score %d\n', ...
        best_track, result.track_name, best_score);
    fprintf('  Match result: %s\n', string(matched));
end
