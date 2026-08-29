# Audio Fingerprinting — MATLAB → Python → Web

A Shazam-style audio fingerprinting system: a faithful Python port of a MATLAB
implementation built for **EE 30025 (Multimedia Signals and Systems)** at Notre
Dame, wrapped in a web app with live microphone identification.

The algorithm follows A. L.-C. Wang, *"An Industrial-Strength Audio Search
Algorithm"*, ISMIR 2003: spectrogram → constellation peak-picking → combinatorial
target-zone hashing → δt-histogram matching.

> **Status: Phase 2 of 8 complete.** DSP core ported and validated. The API,
> ingest pipeline, frontend and project-story pages are not built yet. Sections
> below describe only what exists.

## Layout

```
matlab_reference/   The original MATLAB system. Read-only, checksummed, never
                    modified — it is both the ground truth for validation and
                    the "origin" artifact for the portfolio narrative.
backend/
  fingerprint/      The port: spectrogram, peaks, hashes, database, matcher.
  build_db.py       Build a fingerprint database from a folder of audio.
validation/         MATLAB↔Python parity harness and its report.
data/               Audio corpora (git-ignored) and derived databases.
```

## Parity with the reference implementation

The port reproduces the MATLAB system's hash output **exactly in aggregate** —
167,471 hashes across the 13 original tracks, matching MATLAB's saved database
to the integer — and its noise-robustness surface to *r* = 0.97.

One check is outstanding: per-hash *value* comparison, which needs a MATLAB run
that this machine cannot perform. See
**[validation/PARITY_REPORT.md](validation/PARITY_REPORT.md)** for the full
results, the residual analysis, and precise instructions for closing that gap.

## Setup

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

## Running what exists

Build a database from a folder of audio:

```bash
python -m backend.build_db --audio data/audio_expanded --db data/fingerprints.sqlite
```

Run the parity harness (requires the original 13 tracks locally):

```bash
python validation/parity_check.py --trials 500
```

## Performance

Fingerprinting runs at roughly 0.5 s per 5-minute track and identification at
about 4 ms per query on the 13-track database — measured incidentally while
building, on an M-series Mac. **These are not benchmark results.** Proper
benchmarks (throughput, query latency vs. database size, memory) are Phase 8 and
have not been run.

## Licensing and audio

No audio is committed to this repository, and identification never returns audio
bytes — only metadata. See [data/README.md](data/README.md).
