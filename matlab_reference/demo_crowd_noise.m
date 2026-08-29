%% demo_crowd_noise.m — Presentation Demo
% Identifies "Purple Rain" under 4 crowd noise levels.
% Plays each 7-sec snippet, then shows spectrogram + constellation + histogram.

clc;
fprintf('\n=== Audio Fingerprinting Demo: Purple Rain ===\n\n');

%% CONFIG
audio_folder   = '/Users/leonardodelima/Desktop/audio_tracks';
project_folder = '/Users/leonardodelima/Desktop/MMSS_Shazam';
crowd_noise_path = fullfile(project_folder, 'crowd_noise.mp3');
target_track   = 'purple rain';
snippet_starts = [30, 60, 90, 120];  % different part of song each time
snippet_len    = 7;
snr_levels     = [Inf, 12, 6, 0];
snr_labels     = {'Clean', '12 dB SNR', '6 dB SNR', '0 dB SNR'};

%% LOAD DATABASE
load(fullfile(project_folder, 'fingerprint_db.mat'), 'db', 'params');
target_fs = params.target_fs;
fprintf('Database: %d tracks, %d hashes.\n\n', db.n_tracks, db.total_hashes);

%% FIND TRACK
files = dir(fullfile(audio_folder, '*.wav'));
target_file = '';
for k = 1:numel(files)
    if contains(lower(files(k).name), lower(target_track))
        target_file = fullfile(audio_folder, files(k).name);
        break;
    end
end
if isempty(target_file), error('Track not found: %s', target_track); end
[~, fname] = fileparts(target_file);

[audio_full, fs_orig] = audioread(target_file);
audio_full = mean(audio_full, 2);

[crowd_raw, fs_crowd] = audioread(crowd_noise_path);
crowd_raw = mean(crowd_raw, 2);

%% DEMO LOOP
fprintf('%-16s  %-28s  Score\n', 'Condition', 'Match');
fprintf('%s\n', repmat('-', 1, 52));

results = struct();
for i = 1:numel(snr_levels)
    snr   = snr_levels(i);
    label = snr_labels{i};

    % Extract segment
    s1 = round(snippet_starts(i) * fs_orig) + 1;
    s2 = min(s1 + round(snippet_len * fs_orig) - 1, numel(audio_full));
    clean_snippet = audio_full(s1:s2);

    % Mix noise
    if isinf(snr)
        query = clean_snippet;  fs_q = fs_orig;
    else
        snippet_rs = resample(clean_snippet, target_fs, fs_orig);
        query      = add_crowd_noise(snippet_rs, snr, crowd_raw, fs_crowd, target_fs);
        fs_q       = target_fs;
    end

    % Play
    fprintf('\n[%s — t=%ds]\n', label, snippet_starts(i));
    sound(query, fs_q);
    pause(snippet_len + 0.5);

    % Identify (suppress internal prints)
    result = search_database(query, fs_q, db, params);
    fprintf('%-16s  %-28s  %d\n', label, result.track_name, result.score);

    results(i).label   = label;
    results(i).score   = result.score;
    results(i).result  = result;
    results(i).correct = result.matched && contains(lower(result.track_name), lower(target_track));
    results(i).query   = query;
    results(i).fs_q    = fs_q;
    results(i).clean   = resample(clean_snippet, target_fs, fs_orig);
end

fprintf('%s\n\n', repmat('-', 1, 52));

%% FIGURE 1 — BAR CHART
scores = [results.score];
colors = zeros(numel(results), 3);
for i = 1:numel(results)
    if results(i).correct, colors(i,:) = [0.2 0.65 0.2];
    else,                  colors(i,:) = [0.8 0.2  0.2]; end
end

figure('Name','Match Scores','Position',[50 500 520 340]);
b = bar(scores, 'FaceColor','flat'); b.CData = colors;
set(gca,'XTickLabel',{'Clean','12 dB','6 dB','0 dB'},'FontSize',12);
xlabel('Noise Condition (7-sec snippet)','FontSize',12);
ylabel('Match Score','FontSize',12);
title(sprintf('"%s" — Fingerprint Score vs. Crowd Noise', fname), ...
      'FontSize',13,'Interpreter','none');
grid on; ylim([0, max(scores)*1.3+1]);
for i = 1:numel(scores)
    if results(i).correct, txt='Correct'; clr=[0 0.45 0];
    else, txt='No Match'; clr=[0.7 0 0]; end
    text(i, scores(i)+max(scores)*0.05, txt, ...
         'HorizontalAlignment','center','FontSize',11,'Color',clr,'FontWeight','bold');
end

%% FIGURE 2 — Spectrogram + Constellation + Delta-t Histogram
% Use the most dramatic result: 0 dB (last condition)
idx   = numel(snr_levels);
r     = results(idx);
query = r.query;
fs_q  = r.fs_q;

% Recompute intermediates for plotting
query_rs = resample(query, target_fs, fs_q);
[S, f, t] = compute_spectrogram(query_rs, target_fs, params);
[pf, pt]  = find_peaks_constellation(S, f, t, params);
[q_hashes, q_times] = generate_fingerprints(pf, pt, params);

% Time pairs for the matched track
best_id    = r.result.track_id;
time_pairs = r.result.time_pairs;
if best_id > 0 && ~isempty(time_pairs{best_id})
    pairs   = time_pairs{best_id};
    t_db    = pairs(:,1);
    t_samp  = pairs(:,2);
    delta_t = t_db - t_samp;
else
    delta_t = [];
end

figure('Name','Signal Analysis — 0 dB Crowd Noise','Position',[600 80 720 780]);

% --- Panel 1: Spectrogram ---
subplot(2,1,1);
imagesc(t, f, S); axis xy;
colormap(gca, hot); colorbar;
xlabel('Time (s)'); ylabel('Frequency (Hz)');
title('Spectrogram (0 dB crowd noise)','FontSize',12);

% --- Panel 2: Constellation map ---
subplot(2,1,2);
scatter(t(pt), f(pf), 8, 'c', 'filled');
set(gca,'Color','k');
xlabel('Time (s)'); ylabel('Frequency (Hz)');
title(sprintf('Constellation Map — %d peaks', numel(pf)),'FontSize',12);
xlim([t(1) t(end)]); ylim([f(1) f(end)]);

sgtitle(sprintf('"%s" identified at 0 dB SNR', r.result.track_name), ...
        'FontSize',13,'FontWeight','bold','Interpreter','none');