# Shazam-Style Audio Fingerprinting System
## EE 30025: Multimedia Signals and Systems — Final Project

Implementation of the audio fingerprinting algorithm from:
> A. L.-C. Wang, "An Industrial-Strength Audio Search Algorithm," ISMIR, 2003.

---

## Quick Start

```matlab
% Step 1: Build the database (generates synthetic test tracks if none exist)
main_build_database

% Step 2: Test identification of a noisy snippet
main_identify

% Step 3: Run full evaluation (noise robustness + snippet length)
main_evaluate
```

**To use real music:** Place `.wav` files in `./audio_tracks/` before running Step 1.

---

## Project Structure

| File | Purpose |
|------|---------|
| `main_build_database.m` | Builds the fingerprint database from audio files |
| `main_identify.m` | Identifies a single query snippet (demo) |
| `main_evaluate.m` | Runs SNR × snippet length experiments |
| `get_default_params.m` | All tunable parameters in one place |
| `compute_spectrogram.m` | STFT → power spectrogram (dB) |
| `find_peaks_constellation.m` | Local max detection → constellation map |
| `generate_fingerprints.m` | Combinatorial hashing (anchor + target zone) |
| `build_database.m` | Processes all tracks into hash table |
| `search_database.m` | Query matching via δt histogram |
| `add_noise.m` | Adds white Gaussian noise at specified SNR |
| `plot_fingerprint_analysis.m` | Visualization of pipeline stages |

---

## Algorithm Pipeline

```
Audio Signal
    │
    ▼
┌─────────────────────────┐
│  STFT (Spectrogram)     │  compute_spectrogram.m
│  Hann window, 50% OL    │  → Power in dB vs. time × freq
└─────────────────────────┘
    │
    ▼
┌─────────────────────────┐
│  Peak Detection         │  find_peaks_constellation.m
│  Local max + threshold  │  → Sparse "constellation map"
└─────────────────────────┘
    │
    ▼
┌─────────────────────────┐
│  Combinatorial Hashing  │  generate_fingerprints.m
│  Anchor + Target Zone   │  → 32-bit hashes: [f1, f2, Δt]
│  Fan-out factor F       │
└─────────────────────────┘
    │
    ├── BUILD: Insert (hash → track_id, time) into database
    │
    └── SEARCH: Look up query hashes → collect time pairs
               → histogram of δt per track → peak = match
```

---

## Key Parameters to Experiment With

Edit `get_default_params.m`:

- **`fan_out`** (default: 10) — More pairings = better matching but more storage
- **`peak_threshold_dB`** (default: 10) — Higher = fewer, stronger peaks
- **`peak_neighborhood`** (default: [20,20]) — Larger = sparser constellation
- **`match_threshold`** (default: 5) — Minimum score to declare a match
- **`target_zone_t`** (default: [2,50]) — How far ahead anchors look for targets

---

## References

1. A. L.-C. Wang, "An Industrial-Strength Audio Search Algorithm," ISMIR, 2003.
2. P. Noll, "MPEG Digital Audio Coding," IEEE Signal Processing Magazine, 1997.
