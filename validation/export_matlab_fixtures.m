%% EXPORT_MATLAB_FIXTURES.m
%  Dump ground-truth intermediates from the ORIGINAL MATLAB pipeline so the
%  Python port can be compared against them value by value.
%
%  WHY THIS SCRIPT LIVES IN validation/ AND NOT IN matlab_reference/
%  ----------------------------------------------------------------
%  matlab_reference/ is the preserved origin artifact and is never modified or
%  added to. This script instead puts that folder on the path and calls its
%  functions completely unmodified, so running it cannot change the reference.
%  (The reference folder is also chmod'ed read-only and checksummed in
%  validation/matlab_reference_SHA256SUMS.txt.)
%
%  WHAT IT WRITES
%  --------------
%  validation/fixtures/<track>.mat, each saved with '-v6' so that SciPy can
%  read it directly -- no compression, no MCOS objects, just plain arrays:
%
%      peaks_freq   Nx1 double   1-based frequency bin index of each peak
%      peaks_time   Nx1 double   1-based time frame index of each peak
%      hashes       Mx1 uint32   packed [f1|f2|dt] hashes, in emission order
%      hash_times   Mx1 double   anchor frame index for each hash
%      S_size       1x2 double   spectrogram dimensions
%      S_checksum   1x1 double   sum of the dB spectrogram (cheap drift check)
%
%  HOW TO RUN
%  ----------
%      >> cd <repo root>
%      >> addpath('validation'); export_matlab_fixtures
%
%  Then, back in the shell:
%      $ python validation/parity_check.py
%
%  EE 30025 -> portfolio port. See validation/PARITY_REPORT.md.

clear; clc;

repo_root   = fileparts(fileparts(mfilename('fullpath')));
ref_dir     = fullfile(repo_root, 'matlab_reference');
audio_dir   = fullfile(repo_root, 'data', 'audio_original_13');
out_dir     = fullfile(repo_root, 'validation', 'fixtures');

if ~exist(ref_dir, 'dir')
    error('matlab_reference/ not found at %s', ref_dir);
end
if ~exist(audio_dir, 'dir')
    error(['Audio not found at %s\n' ...
           'The original 13 tracks are git-ignored; copy them in locally.'], audio_dir);
end
if ~exist(out_dir, 'dir'); mkdir(out_dir); end

addpath(ref_dir);   % use the reference implementation UNMODIFIED
params = get_default_params();

wav_files = dir(fullfile(audio_dir, '*.wav'));
fprintf('Exporting fixtures for %d tracks -> %s\n\n', numel(wav_files), out_dir);

for i = 1:numel(wav_files)
    fname = wav_files(i).name;
    fprintf('[%2d/%2d] %s\n', i, numel(wav_files), fname);

    [audio, fs] = audioread(fullfile(audio_dir, fname));
    if size(audio, 2) > 1
        audio = mean(audio, 2);
    end
    if fs ~= params.target_fs
        audio = resample(audio, params.target_fs, fs);
        fs = params.target_fs;
    end

    [S, f, t]            = compute_spectrogram(audio, fs, params);
    [peaks_freq, peaks_time] = find_peaks_constellation(S, f, t, params);
    [hashes, hash_times] = generate_fingerprints(peaks_freq, peaks_time, params);

    S_size     = size(S);
    S_checksum = sum(S(:));

    % '-v6': uncompressed MAT v5, which scipy.io.loadmat reads natively.
    [~, stem] = fileparts(fname);
    save(fullfile(out_dir, [stem '.mat']), '-v6', ...
        'peaks_freq', 'peaks_time', 'hashes', 'hash_times', ...
        'S_size', 'S_checksum');
end

% Also dump the parameter struct actually used, so the Python side can assert
% it was not silently comparing against a differently-tuned run.
save(fullfile(out_dir, '_params.mat'), '-v6', 'params');

fprintf('\nDone. Now run:  python validation/parity_check.py\n');
