#!/usr/bin/env python3
"""
Re-measure ``match_threshold`` on the expanded database.

WHY THIS SCRIPT EXISTS
----------------------
``match_threshold = 5`` was calibrated by the original class project against a
13-track database, and its own documentation says so: "For a small database
(< 50 tracks), 5 is reasonable. For larger databases, increase to reduce false
positives." The demo corpus is now 113 tracks -- 8.7x larger -- so the value
has to be re-derived, not inherited.

The reason it cannot simply be inherited: the score of a TRUE match does not
depend on database size at all (it is set by how much of the query's own
fingerprint survives), but the score of the best FALSE match does. Every
additional track is another chance for coincidental hash collisions to line up
by accident. So the true-score distribution stays put while the impostor
distribution creeps upward, and a threshold chosen against 13 tracks slowly
stops separating them.

METHOD
------
Two populations, measured under identical query conditions:

  GENUINE  -- snippets drawn from tracks that ARE in the database.
  IMPOSTOR -- snippets drawn from the original 13 class tracks, which are NOT
              in the expanded database. Any non-zero score they earn is by
              construction a false alignment.

The impostor set is the useful part of this design. Held-out real music is a
far better negative population than synthetic noise: it has the same spectral
statistics, the same peak density and the same hash distribution as genuine
queries, so it probes the failure mode that actually matters -- real audio the
system has never heard, which is what a live microphone demo will mostly be fed.

From the two distributions, FAR (false accept rate) and FRR (false reject rate)
are computed for every candidate threshold, and a value is recommended.

Usage:
    python validation/tune_threshold.py --trials 200
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from fingerprint import DEFAULT, identify, load_audio  # noqa: E402
from fingerprint import database as db
from fingerprint.degrade import add_noise  # noqa: E402

EXPANDED_DIR = ROOT / "data" / "audio_expanded"
IMPOSTOR_DIR = ROOT / "data" / "audio_original_13"


def _load_pool(folder: Path, params, limit: int | None = None) -> list[tuple[str, np.ndarray]]:
    files = sorted(p for p in folder.iterdir()
                   if p.suffix.lower() in {".wav", ".mp3", ".flac", ".ogg"})
    if limit:
        files = files[:limit]
    pool = []
    for p in files:
        try:
            audio, _fs = load_audio(p, params)
            pool.append((p.name, audio))
        except Exception:
            continue
    return pool


def _sample(pool, rng, snip_len, snr, fs):
    """Draw one random snippet, optionally degraded."""
    name, audio = pool[rng.integers(len(pool))]
    dur = len(audio) / fs
    if dur < snip_len + 1:
        return None, None
    start = rng.random() * (dur - snip_len)
    s0 = int(round(start * fs))
    snippet = audio[s0:s0 + int(round(snip_len * fs))]
    if snr is not None:
        snippet = add_noise(snippet, float(snr), rng)
    return name, snippet


def run(args) -> int:
    params = DEFAULT
    fs = params.target_fs
    conn = db.connect(args.db)
    id_by_file = db.get_track_files(conn)
    stats = db.stats(conn)

    print("=" * 74)
    print("match_threshold re-measurement")
    print("=" * 74)
    print(f"  database : {stats['n_tracks']} tracks, "
          f"{stats['total_hashes']:,} hashes ({stats['unique_hashes']:,} unique)")
    print(f"  inherited threshold : {params.match_threshold} "
          f"(calibrated on 13 tracks)")

    genuine_pool = _load_pool(EXPANDED_DIR, params)
    impostor_pool = _load_pool(IMPOSTOR_DIR, params)
    print(f"  genuine pool  : {len(genuine_pool)} tracks (in database)")
    print(f"  impostor pool : {len(impostor_pool)} tracks (held out, NOT in database)\n")
    if not impostor_pool:
        print("ERROR: no impostor audio. This measurement needs the original 13 "
              "tracks in data/audio_original_13/.", file=sys.stderr)
        return 2

    rng = np.random.default_rng(args.seed)
    conditions = [(L, s) for L in args.lengths for s in args.snrs]

    genuine: list[dict] = []
    impostor: list[dict] = []
    t0 = time.time()

    for snip_len, snr in conditions:
        for _ in range(args.trials):
            name, snip = _sample(genuine_pool, rng, snip_len, snr, fs)
            if snip is not None:
                res = identify(conn, snip, fs, params)
                top = res.ranked[0] if res.ranked else None
                genuine.append({
                    "length_s": snip_len, "snr": snr,
                    "top_score": int(top.score) if top else 0,
                    "correct_track": bool(top and top.track_id == id_by_file[name]),
                    "true_score": int(next(
                        (r.score for r in res.ranked
                         if r.track_id == id_by_file[name]), 0)),
                })
            name, snip = _sample(impostor_pool, rng, snip_len, snr, fs)
            if snip is not None:
                res = identify(conn, snip, fs, params)
                top = res.ranked[0] if res.ranked else None
                impostor.append({
                    "length_s": snip_len, "snr": snr,
                    "top_score": int(top.score) if top else 0,
                })
        g = [x["top_score"] for x in genuine if x["length_s"] == snip_len and x["snr"] == snr]
        i = [x["top_score"] for x in impostor if x["length_s"] == snip_len and x["snr"] == snr]
        print(f"  {snip_len:2d}s @ {str(snr)+'dB' if snr is not None else 'clean':>7}: "
              f"genuine median={np.median(g):6.0f} p05={np.percentile(g,5):5.0f} | "
              f"impostor max={max(i):3d} p99={np.percentile(i,99):4.0f}")

    elapsed = time.time() - t0
    conn.close()

    g_true = np.array([x["true_score"] for x in genuine])
    i_top = np.array([x["top_score"] for x in impostor])

    print(f"\n  {len(genuine)} genuine + {len(impostor)} impostor queries "
          f"in {elapsed:.0f}s\n")

    # --- FAR / FRR sweep ---------------------------------------------------
    print("  thr    FAR      FRR    (FAR = impostor accepted; "
          "FRR = genuine rejected)")
    rows = []
    for thr in range(1, 41):
        far = float(np.mean(i_top >= thr))
        frr = float(np.mean(g_true < thr))
        rows.append({"threshold": thr, "far": far, "frr": frr})
        if thr <= 20 or thr % 5 == 0:
            flag = ""
            if thr == params.match_threshold:
                flag = "  <- inherited"
            print(f"  {thr:3d}  {far:6.2%}  {frr:6.2%}{flag}")

    # --- Recommendation ----------------------------------------------------
    # Criterion: the lowest threshold with ZERO observed false accepts. A false
    # accept -- confidently naming the wrong song -- is the failure a live demo
    # cannot survive; a false reject just asks the user to try again. They are
    # not symmetric costs, so an equal-error-rate criterion would be the wrong
    # one here.
    zero_far = [r for r in rows if r["far"] == 0.0]
    recommended = zero_far[0]["threshold"] if zero_far else rows[-1]["threshold"]
    rec_row = next(r for r in rows if r["threshold"] == recommended)
    inherited = next(r for r in rows if r["threshold"] == params.match_threshold)

    max_imp = int(i_top.max())
    print(f"\n  impostor score distribution: max={max_imp}, "
          f"p99={np.percentile(i_top,99):.0f}, median={np.median(i_top):.0f}")
    print(f"  genuine true-score distribution: min={int(g_true.min())}, "
          f"p05={np.percentile(g_true,5):.0f}, median={np.median(g_true):.0f}")
    print(f"\n  inherited threshold {params.match_threshold}: "
          f"FAR={inherited['far']:.2%}  FRR={inherited['frr']:.2%}")
    print(f"  RECOMMENDED threshold {recommended}: "
          f"FAR={rec_row['far']:.2%}  FRR={rec_row['frr']:.2%}")

    # --- Per-condition breakdown -------------------------------------------
    # The aggregate FRR above averages over every condition tested, including
    # 3 s at 0 dB SNR, which is close to unrecognisable for any fingerprinting
    # system. Quoting only the aggregate would make a good threshold look
    # terrible. What a user of the live demo actually experiences is the
    # 10-15 s rows.
    print("\n  Per-condition false-reject rate (genuine query not identified):")
    print(f"  {'condition':<16}{'FRR@' + str(params.match_threshold):>10}"
          f"{'FRR@' + str(recommended):>10}   cost of raising")
    per_condition = []
    for snip_len in args.lengths:
        for snr in args.snrs:
            sel = [x["true_score"] for x in genuine
                   if x["length_s"] == snip_len and x["snr"] == snr]
            if not sel:
                continue
            arr = np.array(sel)
            f_old = float(np.mean(arr < params.match_threshold))
            f_new = float(np.mean(arr < recommended))
            per_condition.append({
                "length_s": snip_len, "snr_db": snr,
                "frr_inherited": f_old, "frr_recommended": f_new,
            })
            print(f"  {str(snip_len)+'s @ '+str(snr)+' dB':<16}"
                  f"{f_old:>9.1%}{f_new:>10.1%}   {f_new - f_old:+.1%}")

    out = {
        "generated": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "per_condition": per_condition,
        "database": {**stats, "path": str(args.db)},
        "inherited_threshold": params.match_threshold,
        "recommended_threshold": recommended,
        "trials_per_condition": args.trials,
        "lengths_s": args.lengths, "snrs_db": args.snrs, "seed": args.seed,
        "n_genuine": len(genuine), "n_impostor": len(impostor),
        "impostor_max": max_imp,
        "impostor_p99": float(np.percentile(i_top, 99)),
        "genuine_true_min": int(g_true.min()),
        "genuine_true_p05": float(np.percentile(g_true, 5)),
        "sweep": rows,
        "elapsed_s": round(elapsed, 1),
    }
    args.json.write_text(json.dumps(out, indent=2))
    print(f"\n  -> {args.json}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", type=Path, default=ROOT / "data" / "fingerprints.sqlite")
    ap.add_argument("--trials", type=int, default=150,
                    help="Trials per (length, SNR) condition, per population.")
    ap.add_argument("--lengths", type=int, nargs="+", default=[3, 5, 10, 15])
    ap.add_argument("--snrs", type=int, nargs="+", default=[0, 6, 15])
    ap.add_argument("--seed", type=int, default=20260829)
    ap.add_argument("--json", type=Path,
                    default=ROOT / "validation" / "threshold_tuning.json")
    return run(ap.parse_args())


if __name__ == "__main__":
    raise SystemExit(main())
