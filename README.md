# Audio Fingerprinting — MATLAB → Python → browser

A Shazam-style audio identification system: a faithful Python port of a MATLAB
implementation built for **EE 30025 (Multimedia Signals and Systems)** at Notre
Dame, wrapped in a web app with live microphone identification.

The algorithm follows A. L.-C. Wang, *"An Industrial-Strength Audio Search
Algorithm"*, ISMIR 2003 — spectrogram → constellation peak-picking →
combinatorial target-zone hashing → δt-histogram matching.

| | |
|---|---|
| Demo corpus | 393 Creative Commons tracks (113 CC BY, 280 CC BY-NC), 25.6 h |
| Fingerprints | 3,999,308 hashes (1,917,095 unique) |
| Query latency | ~30 ms for a 10 s clip, end to end (incidental, see below) |
| Parity with MATLAB | hash count **exact** (167,471 = 167,471); accuracy surface *r* = 0.97 |
| Tests | 86, all on synthesised signals |

---

## What is interesting here

**The port is validated, not asserted.** Total hash count across the 13 original
tracks matches the saved MATLAB database exactly. Getting there required
agreeing with MATLAB on details its own comments get wrong — see
[the parity report](validation/PARITY_REPORT.md). One class of check is
*not* done, and the report says so plainly rather than rounding up to "verified".

**The threshold was re-measured, not inherited.** `match_threshold = 5` was
calibrated against 13 tracks. At 113 it admitted a 2.85% false-accept rate and
the measured value was 8. When the corpus grew to 393 the highest impostor
score rose by one, as the first measurement predicted, and the deployed value
is now 9. See [docs/threshold.md](docs/threshold.md).

**The ingest pipeline checks licences per track.** 343 of 456 candidates — 75% —
were *not* attribution-only and were quarantined for human review rather than
swept in. Review then accepted plain CC BY-NC for this non-commercial demo,
and `--requeue` re-checked each of those tracks against its source before
fetching it. See [docs/ingest.md](docs/ingest.md).

**Remixes are the hard case, and it is measured.** ccMixter is a remix
community: many tracks share stems verbatim. Taking a 15 s clip from every
track in the corpus, 15 of 393 scored higher against a different track than
against their own, mostly sibling remixes of the same source plus two
14-minute ccMixter Radio episodes that contain other tracks whole. A
landmark fingerprinter identifies *recordings*, so a remix that reuses a
recording is genuinely ambiguous to it.

**No audio ever leaves the API.** Identification returns metadata only, and
that is enforced structurally rather than by convention.

---

## Layout

```
matlab_reference/    The original MATLAB system. Read-only, checksummed,
                     never modified — both the validation ground truth and
                     the "origin" artifact for the project story.
backend/
  fingerprint/       The port: spectrogram, peaks, hashes, database, matcher.
  ingest/            Dataset pipeline: sources, licences, validation, manifest.
  api/               FastAPI service.
  tests/             86 tests, no audio required.
  build_db.py        Build a fingerprint database from a folder of audio.
frontend/            Vanilla JS: mic capture, results, Origins pages.
validation/          MATLAB↔Python parity harness, threshold measurement.
docs/                Ingest and threshold design notes.
data/                Audio corpora (git-ignored) and derived databases.
```

## Setup

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

## Run it

Build a database from a folder of audio:

```bash
python -m backend.build_db --audio data/audio_expanded --db data/fingerprints.sqlite
```

Or build one from your own music library. Folders are walked recursively,
title and artist come from the files' tags, and `.m4a` is decoded through
macOS's `afconvert`. Your library is not redistributable, so it goes in its own
database and is served only when you ask for it locally:

```bash
python -m backend.build_db --audio ~/Music/Music/Media.localized --db data/library.sqlite --corpus library
```

```bash
FINGERPRINT_DB=data/library.sqlite FINGERPRINT_CORPUS=library uvicorn backend.api.app:app --port 8000
```

Start the API:

```bash
FINGERPRINT_DB=data/fingerprints.sqlite uvicorn backend.api.app:app --port 8000
```

Serve the frontend (separate process — the API mounts no static files by design):

```bash
python frontend/serve.py
```

Then open <http://127.0.0.1:5173>.

## Fetch more tracks

```bash
python -m backend.ingest.fetch --source ccmixter --limit 200
```

```bash
python -m backend.ingest.fetch --review
```

## Test

```bash
pytest
```

The suite runs on synthesised signals and needs no audio files, which is why CI
can run it on a fresh clone.

---

## The MATLAB → Python migration

The MATLAB code in `matlab_reference/` is the reference implementation. It is
`chmod -R a-w`, SHA-256 manifested, and CI fails if a checksum changes.

The port is a translation, not a reimplementation. Where it necessarily differs,
the difference is documented at the point it occurs:

| Concern | MATLAB | Python | Why |
|---|---|---|---|
| Peak detection | `imdilate` + nested per-cell loops | `maximum_filter` / `uniform_filter` | The loops would take minutes per track. Both filters are shown to be the *same* computation, including edge handling. |
| Hash storage | `containers.Map`, hash-as-string | SQLite, hash as integer | Strings cost ~4× the space and a much slower index. Hash *values* are unchanged. |
| Fan-out selection | forward scan with `break` | `searchsorted` + slice | Preserves the exact selection rule: the F **earliest** qualifying targets in scan order, not the nearest or strongest. |
| Resampling | `resample` (Kaiser β=5) | `resample_poly` | Not bit-identical. This is the port's one known numeric divergence. |
| Indexing | 1-based | **1-based, deliberately** | Peak indices are packed straight into the hash; a 0-based port would produce a consistent but incompatible hash space. |

Three details in the MATLAB source are easy to translate wrongly because its
comments disagree with its code:

- `peak_neighborhood = [15, 15]` is described as a "neighborhood size" but used
  as a **half-width** (`se = ones(2*15+1, 2*15+1)`) — a 31×31 region.
- The local-mean window is **edge-truncated**: MATLAB clamps the slice bounds,
  so windows near an edge average over fewer cells. No default SciPy boundary
  mode does this.
- `imdilate` pads with **−∞**, not by reflection.

Each has a regression test.

### What is verified, and what is not

Verified: parameter equality, track inventory, **exact** total hash count,
hash-layout well-formedness, 13/13 known-query identification with offsets
accurate to under one 64 ms frame, and a noise-robustness surface correlating
with MATLAB's at *r* = 0.970.

**Not verified: per-hash *value* parity.** MATLAB is not installed on the
development machine, and the saved hash table is a `containers.Map` serialised
as an MCOS opaque object that SciPy cannot decode.
`validation/export_matlab_fixtures.m` closes this in one MATLAB run — it calls
the reference functions unmodified via `addpath` and writes plain `-v6` arrays;
the harness then upgrades that check from SKIP to a real comparison
automatically.

---

## Performance benchmarks

**Not yet measured.** The figures below were observed incidentally while
building, on an Apple-silicon Mac, and are **not** benchmark results — no
warm-up, no repetition, no isolation, single machine.

| Observed | Value |
|---|---|
| Fingerprinting | ~0.5 s per 5-minute track |
| Database build | 393 tracks (25.6 h audio) in 246 s |
| Query latency | ~30 ms median for a 10 s clip, end to end, against 393 tracks / 4.0 M hashes (60 queries) |

A proper benchmark — throughput, query latency against database size, memory,
and the MATLAB-vs-Python comparison that would make the port's speedup a real
claim — has not been run. To be filled in with measured numbers; nothing here
should be quoted until then.

---

## Licensing and audio

No audio is committed to this repository, and `.gitignore` was its first commit,
before any audio was copied in — so there is none anywhere in its history. CI
fails the build if an audio file is ever tracked.

The two corpora, and why identification returns metadata only, are described in
[data/README.md](data/README.md).

The **fingerprint database is fine to ship**: it contains 30-bit integers and
frame offsets, cannot be inverted into audio, and is not the copyrighted work.

## References

1. A. L.-C. Wang, "An Industrial-Strength Audio Search Algorithm," *ISMIR*, 2003.
2. Original course project: EE 30025, Multimedia Signals and Systems, University of Notre Dame.
