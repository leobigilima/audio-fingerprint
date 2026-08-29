%% ANALYZE_CROWD_NOISE.m
%  Quick diagnostic to inspect the crowd noise file before using it.
clear; clc; close all;

%% Load
[crowd_noise, crowd_fs] = audioread('/Users/leonardodelima/Desktop/MMSS_Shazam/crowd_noise.mp3');
if size(crowd_noise, 2) > 1
    crowd_noise = mean(crowd_noise, 2);
end
fprintf('Crowd noise: %.1f sec, fs = %d Hz\n', length(crowd_noise)/crowd_fs, crowd_fs);

%% Waveform
figure('Position', [100 100 900 700]);

subplot(3,1,1);
t = (0:length(crowd_noise)-1) / crowd_fs;
plot(t, crowd_noise);
xlabel('Time (s)'); ylabel('Amplitude');
title('Crowd Noise - Waveform');
xline(10, 'r--', 'Skip = 10s', 'LineWidth', 1.5);
xline(5, 'g--', 'Skip = 5s', 'LineWidth', 1.5);

%% RMS energy in 0.5-sec windows
subplot(3,1,2);
win_len = round(0.5 * crowd_fs);
n_wins = floor(length(crowd_noise) / win_len);
rms_vals = zeros(n_wins, 1);
for w = 1:n_wins
    seg = crowd_noise((w-1)*win_len+1 : w*win_len);
    rms_vals(w) = sqrt(mean(seg.^2));
end
t_rms = (0:n_wins-1) * 0.5 + 0.25; % center of each window
plot(t_rms, 20*log10(rms_vals / max(rms_vals)), 'b-o', 'MarkerSize', 4);
xlabel('Time (s)'); ylabel('RMS Level (dB re max)');
title('RMS Energy Over Time (0.5s windows)');
xline(10, 'r--', 'Skip = 10s', 'LineWidth', 1.5);
xline(5, 'g--', 'Skip = 5s', 'LineWidth', 1.5);
grid on;

%% Spectrum of usable portion (after 10s)
subplot(3,1,3);
skip_samples = 10 * crowd_fs;
usable = crowd_noise(skip_samples+1:end);
N = length(usable);
f = (0:N/2-1) * crowd_fs / N;
Y = abs(fft(usable));
Y = Y(1:N/2);
plot(f, 20*log10(Y / max(Y)));
xlabel('Frequency (Hz)'); ylabel('Magnitude (dB)');
title('Spectrum of Usable Portion (after 10s skip)');
xlim([0 5000]);
grid on;

sgtitle('Crowd Noise Diagnostic', 'FontSize', 14);
saveas(gcf, 'crowd_noise_analysis.png');

%% Print stats
fprintf('\n=== Crowd Noise Stats ===\n');
fprintf('Total duration:     %.1f sec\n', length(crowd_noise)/crowd_fs);
fprintf('Usable duration:    %.1f sec (after 10s skip)\n', length(usable)/crowd_fs);
fprintf('Usable RMS range:   %.1f dB\n', ...
    20*log10(max(rms_vals(round(10/0.5)+1:end)) / min(rms_vals(round(10/0.5)+1:end))));
fprintf('Peak amplitude:     %.4f\n', max(abs(crowd_noise)));
fprintf('Usable mean RMS:    %.4f\n', sqrt(mean(usable.^2)));
fprintf('========================\n');