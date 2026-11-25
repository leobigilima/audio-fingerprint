# Re-measuring `match_threshold`

| Corpus size | Highest impostor score | Deployed threshold |
|------------:|-----------------------:|-------------------:|
| 13 (class project) | n/a | 5 |
| 113 (2026-08-29) | 7 | 8 |
| **393 (2026-11-25)** | **8** | **9** |

The first measurement, at 113 tracks, is the main write-up below. The second
section records what happened when the corpus grew 3.5x, which is the
prediction the first one made.

## 393 tracks: the impostor ceiling rose, as predicted

Accepting CC BY-NC tracks (see [ingest.md](ingest.md)) took the corpus from
113 to 393 tracks and 1.2M to 4.0M hashes. Same method, same seed, same 1,440
queries per population:

| Threshold | False accept | False reject |
|----------:|-------------:|-------------:|
| 4 | 13.13% | 28.33% |
| **5** *(inherited)* | **6.60%** | 31.81% |
| 6 | 2.29% | 35.14% |
| 7 | 0.42% | 37.71% |
| 8 *(previous)* | 0.07% | 40.56% |
| **9** *(recommended)* | **0.00%** | 42.36% |

Highest impostor score: **8** (was 7). Genuine median: **12** (was 11).

The genuine distribution stayed put and the impostor ceiling crept up by one,
which is the asymmetry this document predicts. The inherited 5 now
misidentifies about 1 unknown clip in 15, more than double its 113-track rate.
The previous 8 admitted 1 false accept in 1,440. At 9 the cost in the
conditions a live demo works in is small:

| Condition | FRR @ 5 | FRR @ 9 | Cost of raising |
|-----------|--------:|--------:|----------------:|
| 10 s @ 6 dB | 11.7% | 20.8% | +9.2% |
| 10 s @ 15 dB | 3.3% | 5.8% | +2.5% |
| 15 s @ 6 dB | 2.5% | 7.5% | +5.0% |
| **15 s @ 15 dB** | **0.0%** | **1.7%** | **+1.7%** |

The caveat below about 13 impostor recordings applies with more force now:
the corpus is 30x the impostor set.

---

# The original measurement: 113 tracks

The original system used `match_threshold = 5`, calibrated against 13 tracks.
Its own documentation flagged the limit:

> "For a small database (< 50 tracks), 5 is reasonable. For larger databases,
> increase to reduce false positives." — `get_default_params.m`

The demo corpus is 113 tracks. This is the measurement, not an assumption.

## Why the value cannot simply be inherited

A **true** match's score depends only on how much of the query's own fingerprint
survives degradation. It does not change when the database grows.

The best **false** match's score does. Every additional track is another chance
for coincidental hash collisions to line up at a consistent time offset by
accident.

So the genuine distribution stays put while the impostor distribution creeps
upward, and a threshold chosen at 13 tracks quietly stops separating them.
Nothing announces this — the system just starts confidently naming wrong songs.

## Method

Two populations, identical query conditions (4 snippet lengths × 3 SNRs ×
120 trials each = 1,440 queries per population):

- **Genuine** — snippets from tracks that *are* in the database.
- **Impostor** — snippets from the original 13 class tracks, which are **not**
  in the expanded database. Any score they earn is by construction a false
  alignment.

The impostor set is the point of the design. Held-out real music is a far better
negative population than synthetic noise: same spectral statistics, same peak
density, same hash distribution as a genuine query. It probes the failure mode
that actually matters — real audio the system has never heard, which is most of
what a live microphone demo gets fed.

This is also the second use the non-redistributable original 13 earn: ground
truth for the MATLAB parity check, and a held-out impostor set here.

## Result

| Threshold | False accept | False reject |
|----------:|-------------:|-------------:|
| 3 | 48.75% | 22.36% |
| 4 | 6.74% | 28.61% |
| **5** *(inherited)* | **2.85%** | 32.08% |
| 6 | 0.69% | 35.49% |
| 7 | 0.14% | 38.96% |
| **8** *(recommended)* | **0.00%** | 41.60% |

Highest impostor score observed: **7**. Genuine median: **11**.

**At 113 tracks the inherited threshold of 5 admits a 2.85% false-accept
rate** — roughly one in 35 unknown clips confidently misidentified.

## Why 8, and why the false-reject column is not the objection

The aggregate false-reject figures above average over every condition tested,
including 3 s at 0 dB SNR — close to unrecognisable for any fingerprinting
system. That makes the aggregate misleading. Per condition:

| Condition | FRR @ 5 | FRR @ 8 | Cost of raising |
|-----------|--------:|--------:|----------------:|
| 3 s @ 0 dB | 91.7% | 96.7% | +5.0% |
| 3 s @ 6 dB | 69.2% | 82.5% | +13.3% |
| 5 s @ 6 dB | 35.0% | 49.2% | +14.2% |
| 10 s @ 6 dB | 12.5% | 19.2% | +6.7% |
| 10 s @ 15 dB | 5.0% | 7.5% | +2.5% |
| 15 s @ 6 dB | 5.0% | 8.3% | +3.3% |
| **15 s @ 15 dB** | **0.8%** | **0.8%** | **+0.0%** |

The cost concentrates in short, noisy clips that already fail most of the time
at either threshold. In the conditions a live microphone demo actually operates
in — 10–15 s at reasonable SNR — raising the threshold costs between nothing and
3 percentage points.

The selection criterion is **the lowest threshold with zero observed false
accepts**, not an equal-error rate. Confidently naming the wrong song is the
failure a demo cannot survive; asking the user to try again is not. The costs
are not symmetric, so a criterion that treats them as symmetric is the wrong
one.

## How it is applied

`Params.match_threshold` stays **5**. That object is the reference system, and
`validation/parity_check.py` compares against it — changing it would silently
invalidate the parity report.

The deviation is explicit and separate:

```python
DEFAULT = Params()                          # the reference system
DEPLOY  = DEFAULT.replace(match_threshold=9)  # what the live API runs (8 before 2026-11-25)
```

The two differ in exactly one value, and none of the hash-affecting parameters,
so both read the same database — verified by `database.params_signature`.

## Limit of this result

The impostor population is 1,440 queries drawn from only **13 distinct
recordings**. That is enough to establish that 5 is too low at this corpus size.
It is *not* enough to claim the true false-accept rate at 8 is exactly zero — 13
recordings is a narrow sample of "music this system has never heard."

Re-measure with a wider impostor set before treating 8 as settled for a
substantially larger corpus. The rate at which this needs redoing is roughly the
rate at which the corpus grows by an order of magnitude.

## Reproducing

```bash
python validation/tune_threshold.py --trials 120
```

Requires both corpora locally. Full output: `validation/threshold_tuning.json`.
