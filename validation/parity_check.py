#!/usr/bin/env python3
"""
MATLAB <-> Python parity validation.

Runs in two tiers, and reports honestly about which ones actually ran.

  TIER A -- artifact parity (always runs, needs no MATLAB installation)
      Compares the Python port against ground truth recoverable from the
      committed MATLAB outputs in matlab_reference/:
        A1  parameters match the struct stored inside fingerprint_db.mat
        A2  track inventory matches
        A3  TOTAL HASH COUNT over all 13 tracks matches db.total_hashes
        A4  the hash space is structurally well-formed (30-bit, field layout)

  TIER B -- value parity (needs one MATLAB run first)
      Requires validation/fixtures/, produced by running
      validation/export_matlab_fixtures.m in MATLAB. Compares, per track:
        B1  constellation peak COUNT
        B2  constellation peak POSITIONS (set overlap, exact coordinates)
        B3  hash count and hash VALUES, in emission order
        B4  spectrogram shape and dB checksum

  TIER C -- behavioural parity (always runs, needs no MATLAB)
      Re-runs the original SNR x snippet-length experiment in Python and
      compares the accuracy surface against MATLAB's stored accuracy_matrix
      from evaluation_results.mat.

WHY TIER A CAN BE TRUSTED WITHOUT TIER B
----------------------------------------
A3 is a single integer, but it is an integer that every decision in the
pipeline feeds into: each of ~17,800 peaks depends on a local-max comparison, a
prominence threshold, and a per-frame density cap with tie-breaking, and each
peak's hash contribution depends on target-zone boundaries and fan-out
truncation. A port with an off-by-one neighbourhood, a wrong edge-padding mode,
an unstable sort, or an inclusive/exclusive boundary error does not land on the
same total by luck. It is strong evidence -- but it is evidence about counts,
not values, and this script says so rather than calling the job done.

Usage:
    python validation/parity_check.py                # tiers A and C
    python validation/parity_check.py --skip-eval    # tier A only (fast)
    python validation/parity_check.py --report out.md
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import scipy.io as sio

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from fingerprint import (  # noqa: E402
    DEFAULT,
    Params,
    compute_spectrogram,
    find_peaks_constellation,
    generate_fingerprints,
    identify,
    load_audio,
)
from fingerprint import (
    database as db,
)
from fingerprint.degrade import add_noise  # noqa: E402

AUDIO_DIR = ROOT / "data" / "audio_original_13"
REF_DIR = ROOT / "matlab_reference"
FIXTURES = ROOT / "validation" / "fixtures"

# ANSI-free status markers so the output pastes cleanly into markdown.
PASS, FAIL, SKIP, WARN = "PASS", "FAIL", "SKIP", "WARN"


class Report:
    """Collects check results so the summary cannot disagree with the detail."""

    def __init__(self) -> None:
        self.rows: list[tuple[str, str, str, str]] = []

    def add(self, tier: str, name: str, status: str, detail: str = "") -> None:
        self.rows.append((tier, name, status, detail))
        print(f"  [{status}] {name}" + (f" -- {detail}" if detail else ""))

    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for _, _, s, _ in self.rows:
            out[s] = out.get(s, 0) + 1
        return out

    @property
    def ok(self) -> bool:
        return self.counts().get(FAIL, 0) == 0


# --------------------------------------------------------------------------
# Tier A: artifact parity
# --------------------------------------------------------------------------

MATLAB_PARAM_MAP = {
    "target_fs": "target_fs", "window_size": "window_size",
    "overlap_ratio": "overlap_ratio", "freq_range": "freq_range",
    "peak_neighborhood": "peak_neighborhood",
    "peak_threshold_dB": "peak_threshold_dB",
    "max_peaks_per_frame": "max_peaks_per_frame",
    "target_zone_t": "target_zone_t", "target_zone_f": "target_zone_f",
    "fan_out": "fan_out", "freq_bits": "freq_bits", "dt_bits": "dt_bits",
    "match_threshold": "match_threshold",
}


def tier_a(rep: Report, params: Params, db_path: Path | None = None) -> dict:
    print("\n--- TIER A: artifact parity (vs matlab_reference/fingerprint_db.mat) ---")
    mat = sio.loadmat(REF_DIR / "fingerprint_db.mat",
                      struct_as_record=False, squeeze_me=True)
    mdb, mp = mat["db"], mat["params"]

    # A1: parameters
    mismatched = []
    for py_name, ml_name in MATLAB_PARAM_MAP.items():
        py_v = getattr(params, py_name)
        ml_v = getattr(mp, ml_name)
        py_arr = np.atleast_1d(np.asarray(py_v, dtype=float))
        ml_arr = np.atleast_1d(np.asarray(ml_v, dtype=float))
        if py_arr.shape != ml_arr.shape or not np.allclose(py_arr, ml_arr):
            mismatched.append(f"{py_name}: py={py_v} matlab={ml_v}")
    rep.add("A", "A1 parameters identical to MATLAB-stored struct",
            PASS if not mismatched else FAIL,
            "all 13 hash-affecting + threshold params match"
            if not mismatched else "; ".join(mismatched))

    # A2 + A3: run the Python pipeline over the same 13 tracks
    ml_names = [str(n) for n in np.atleast_1d(mdb.track_names)]
    files = sorted(p for p in AUDIO_DIR.glob("*.wav"))
    per_track = []
    total_hashes = total_peaks = 0
    t0 = time.time()
    for path in files:
        audio, fs = load_audio(path, params)
        S, _f, _t = compute_spectrogram(audio, fs, params)
        pf, pt = find_peaks_constellation(S, params)
        h, ht = generate_fingerprints(pf, pt, params)
        per_track.append({
            "filename": path.name, "duration_s": round(len(audio) / fs, 1),
            "frames": int(S.shape[1]), "peaks": int(len(pf)),
            "hashes": int(len(h)),
            "fan_out": round(len(h) / max(len(pf), 1), 2),
        })
        total_hashes += len(h)
        total_peaks += len(pf)
    elapsed = time.time() - t0

    py_names = sorted(p.name for p in files)
    rep.add("A", "A2 track inventory identical",
            PASS if py_names == sorted(ml_names) else FAIL,
            f"{len(py_names)} tracks")

    ml_total = int(mdb.total_hashes)
    rep.add("A", "A3 total hash count over all 13 tracks",
            PASS if total_hashes == ml_total else FAIL,
            f"python={total_hashes}  matlab={ml_total}"
            + ("  (exact)" if total_hashes == ml_total
               else f"  delta={total_hashes - ml_total} "
                    f"({100*(total_hashes-ml_total)/ml_total:+.3f}%)"))

    # A4: structural well-formedness of the hash space
    audio, fs = load_audio(files[0], params)
    S, _f, _t = compute_spectrogram(audio, fs, params)
    pf, pt = find_peaks_constellation(S, params)
    h, ht = generate_fingerprints(pf, pt, params)
    bits_ok = h.dtype == np.uint32 and int(h.max()) < (1 << 30)
    f1 = (h >> np.uint32(params.freq_bits + params.dt_bits))
    f2 = (h >> np.uint32(params.dt_bits)) & np.uint32((1 << params.freq_bits) - 1)
    dtv = h & np.uint32((1 << params.dt_bits) - 1)
    fields_ok = (
        int(f1.min()) >= 1 and int(f1.max()) <= S.shape[0]
        and int(f2.min()) >= 1 and int(f2.max()) <= S.shape[0]
        and int(dtv.min()) >= params.target_zone_t[0]
        and int(dtv.max()) <= params.target_zone_t[1]
    )
    rep.add("A", "A4 hash layout well-formed",
            PASS if (bits_ok and fields_ok) else FAIL,
            f"uint32, max={int(h.max())} < 2^30; f1,f2 in [1,{S.shape[0]}]; "
            f"dt in [{int(dtv.min())},{int(dtv.max())}] "
            f"subset of {list(params.target_zone_t)}")


    # A5: known-query identification, following main_identify.m's protocol
    # exactly -- a 10 s snippet from the MIDDLE of each track at 6 dB SNR,
    # searched against the 13-track database. This is requirement (c) of the
    # validation spec: match results on a known query.
    #
    # The MATLAB batch test printed its results to the console and never saved
    # them, so there is no stored MATLAB number to diff against here. What is
    # verified is that the Python port, run under the reference protocol,
    # identifies every track -- and the per-track scores are recorded so a
    # future MATLAB run can be compared against them.
    known_query = None
    if db_path is not None and Path(db_path).exists():
        conn = db.connect(db_path)
        id_by_file = db.get_track_files(conn)
        rng = np.random.default_rng(20260829)
        rows, n_correct = [], 0
        for path in files:
            audio, fs = load_audio(path, params)
            dur = len(audio) / fs
            start = max(0.0, (dur - 10.0) / 2.0)
            s0 = int(round(start * fs))
            snippet = audio[s0:s0 + int(round(10.0 * fs))]
            noisy = add_noise(snippet, 6.0, rng)
            res = identify(conn, noisy, fs, params)
            hit = bool(res.matched
                       and res.best.track_id == id_by_file[path.name])
            n_correct += hit
            rows.append({
                "filename": path.name,
                "correct": hit,
                "score": int(res.ranked[0].score) if res.ranked else 0,
                "runner_up": int(res.ranked[1].score) if len(res.ranked) > 1 else 0,
                "offset_s": round(res.best.offset_s, 2) if res.best else None,
                "true_offset_s": round(start, 2),
            })
        conn.close()
        scores = [r["score"] for r in rows]
        runners = [r["runner_up"] for r in rows]
        known_query = {
            "protocol": "10 s snippet from track midpoint, white noise @ 6 dB SNR",
            "n_correct": n_correct, "n_total": len(rows),
            "min_score": int(min(scores)), "max_runner_up": int(max(runners)),
            "per_track": rows,
        }
        rep.add("A", "A5 known-query identification (main_identify.m protocol)",
                PASS if n_correct == len(rows) else FAIL,
                f"{n_correct}/{len(rows)} correct; lowest true score={min(scores)}, "
                f"highest wrong-track score={max(runners)} "
                f"(threshold={params.match_threshold})")

    return {
        "per_track": per_track, "total_hashes": total_hashes,
        "total_peaks": total_peaks, "matlab_total_hashes": ml_total,
        "elapsed_s": round(elapsed, 1),
        "matlab_track_names": ml_names,
        "known_query": known_query,
    }


# --------------------------------------------------------------------------
# Tier B: value parity (requires MATLAB-exported fixtures)
# --------------------------------------------------------------------------

def tier_b(rep: Report, params: Params) -> dict | None:
    print("\n--- TIER B: value parity (vs validation/fixtures/) ---")
    fixtures = sorted(FIXTURES.glob("*.mat")) if FIXTURES.exists() else []
    fixtures = [f for f in fixtures if not f.name.startswith("_")]
    if not fixtures:
        rep.add("B", "B* per-track value parity", SKIP,
                "no fixtures; run validation/export_matlab_fixtures.m in MATLAB")
        return None

    results = []
    for fx in fixtures:
        m = sio.loadmat(fx, squeeze_me=True)
        audio_path = AUDIO_DIR / (fx.stem + ".wav")
        if not audio_path.exists():
            rep.add("B", f"B* {fx.stem}", SKIP, "audio file missing")
            continue

        audio, fs = load_audio(audio_path, params)
        S, _f, _t = compute_spectrogram(audio, fs, params)
        pf, pt = find_peaks_constellation(S, params)
        h, ht = generate_fingerprints(pf, pt, params)

        ml_pf = np.atleast_1d(m["peaks_freq"]).astype(np.int64)
        ml_pt = np.atleast_1d(m["peaks_time"]).astype(np.int64)
        ml_h = np.atleast_1d(m["hashes"]).astype(np.uint32)
        ml_shape = tuple(np.atleast_1d(m["S_size"]).astype(int).tolist())

        py_set = set(zip(pf.tolist(), pt.tolist(), strict=True))
        ml_set = set(zip(ml_pf.tolist(), ml_pt.tolist(), strict=True))
        inter = len(py_set & ml_set)
        union = len(py_set | ml_set)

        hset_py, hset_ml = set(h.tolist()), set(ml_h.tolist())
        h_inter = len(hset_py & hset_ml)
        exact_order = (len(h) == len(ml_h) and bool(np.array_equal(h, ml_h)))

        results.append({
            "track": fx.stem,
            "spec_shape_py": list(S.shape), "spec_shape_ml": list(ml_shape),
            "spec_shape_match": list(S.shape) == list(ml_shape),
            "peaks_py": int(len(pf)), "peaks_ml": int(len(ml_pf)),
            "peaks_jaccard": round(inter / union, 6) if union else 1.0,
            "peaks_exact": py_set == ml_set,
            "hashes_py": int(len(h)), "hashes_ml": int(len(ml_h)),
            "hash_jaccard": round(h_inter / len(hset_py | hset_ml), 6)
            if (hset_py | hset_ml) else 1.0,
            "hashes_bit_exact_in_order": exact_order,
            "S_checksum_py": float(S.sum()),
            "S_checksum_ml": float(m["S_checksum"]),
        })

    n = len(results)
    shape_ok = sum(r["spec_shape_match"] for r in results)
    peaks_exact = sum(r["peaks_exact"] for r in results)
    hash_exact = sum(r["hashes_bit_exact_in_order"] for r in results)
    mean_pj = float(np.mean([r["peaks_jaccard"] for r in results]))
    mean_hj = float(np.mean([r["hash_jaccard"] for r in results]))

    rep.add("B", "B4 spectrogram shape", PASS if shape_ok == n else FAIL,
            f"{shape_ok}/{n} tracks")
    rep.add("B", "B1 peak counts within 1%",
            PASS if all(abs(r["peaks_py"] - r["peaks_ml"])
                        <= 0.01 * max(r["peaks_ml"], 1) for r in results) else FAIL,
            f"mean |delta| = "
            f"{np.mean([abs(r['peaks_py']-r['peaks_ml']) for r in results]):.1f} peaks")
    rep.add("B", "B2 peak positions",
            PASS if mean_pj > 0.99 else (WARN if mean_pj > 0.95 else FAIL),
            f"mean Jaccard = {mean_pj:.6f}; exact on {peaks_exact}/{n} tracks")
    rep.add("B", "B3 hash values",
            PASS if mean_hj > 0.99 else (WARN if mean_hj > 0.95 else FAIL),
            f"mean Jaccard = {mean_hj:.6f}; bit-exact in order on {hash_exact}/{n}")

    return {"per_track": results}


# --------------------------------------------------------------------------
# Tier C: behavioural parity (SNR x snippet length)
# --------------------------------------------------------------------------

def tier_c(rep: Report, params: Params, db_path: Path, seed: int = 20260829,
           n_trials: int | None = None) -> dict:
    print("\n--- TIER C: behavioural parity (vs evaluation_results.mat) ---")
    ml = sio.loadmat(REF_DIR / "evaluation_results.mat", squeeze_me=True)
    ml_acc = np.asarray(ml["accuracy_matrix"], dtype=float)
    snrs = np.atleast_1d(ml["snr_values"]).astype(int)
    lens = np.atleast_1d(ml["snippet_lengths"]).astype(int)
    ml_trials = int(ml["n_trials"])
    n_trials = n_trials or ml_trials

    conn = db.connect(db_path)

    # Pre-load and resample once; the MATLAB script did the same.
    files = sorted(AUDIO_DIR.glob("*.wav"))
    cache = {}
    for p in files:
        a, fs = load_audio(p, params)
        cache[p.name] = a
    id_by_file = db.get_track_files(conn)

    rng = np.random.default_rng(seed)
    acc = np.zeros((len(snrs), len(lens)))
    score = np.zeros((len(snrs), len(lens)))
    fs = params.target_fs
    t0 = time.time()

    for si, snr in enumerate(snrs):
        for li, snip_len in enumerate(lens):
            correct = 0
            total_score = 0.0
            for _ in range(n_trials):
                path = files[rng.integers(len(files))]
                audio = cache[path.name]
                total_dur = len(audio) / fs
                if total_dur < snip_len + 1:
                    continue
                start_t = rng.random() * (total_dur - snip_len)
                s0 = int(round(start_t * fs))
                s1 = min(s0 + int(round(snip_len * fs)), len(audio))
                snippet = add_noise(audio[s0:s1], float(snr), rng)
                res = identify(conn, snippet, fs, params)
                if res.matched and res.best.track_id == id_by_file[path.name]:
                    correct += 1
                total_score += res.ranked[0].score if res.ranked else 0
            acc[si, li] = 100.0 * correct / n_trials
            score[si, li] = total_score / n_trials
        print(f"    SNR {snr:+3d} dB : "
              + "  ".join(f"{int(lens[li])}s={acc[si, li]:5.1f}%"
                          for li in range(len(lens))))
    elapsed = time.time() - t0
    conn.close()

    # Comparison. This is the tier where EXACT agreement is not expected and
    # claiming otherwise would be dishonest: both runs draw random tracks,
    # random start positions and random noise, and with 10 trials per cell the
    # binomial standard error is up to +/-15.8 percentage points. The
    # meaningful questions are whether the surfaces agree in trend and whether
    # they agree within sampling error.
    diff = acc - ml_acc
    # Standard error of the DIFFERENCE of two independent proportions. Both
    # sides are noisy, so both variances count:
    #     SE = sqrt( p_py(1-p_py)/n_py  +  p_ml(1-p_ml)/n_ml )
    # Using only the Python trial count would be wrong and would get tighter
    # (i.e. look more demanding) the more Python trials are run, while the
    # MATLAB side stays fixed at n=10 -- so the comparison would fail purely
    # because the Python estimate got BETTER. The n=10 MATLAB term dominates
    # this expression, which is the honest statement of the situation: the
    # resolution of this comparison is capped by the reference run, not by us.
    p_py, p_ml = acc / 100.0, ml_acc / 100.0
    se_cell = 100.0 * np.sqrt(
        p_py * (1 - p_py) / n_trials + p_ml * (1 - p_ml) / ml_trials
    )
    agree = np.where(se_cell > 0, np.abs(diff) <= 2 * se_cell, np.abs(diff) == 0)
    within_2se = float(np.mean(agree)) * 100
    se = float(np.mean(se_cell))

    # Monotonic trends are the structural claim: accuracy should rise with both
    # SNR and snippet length. That is a property of the algorithm, not of the
    # random draw, so it IS expected to hold.
    mono_snr = bool(np.all(np.diff(acc.mean(axis=1)) >= -12))
    mono_len = bool(np.all(np.diff(acc.mean(axis=0)) >= -12))

    corr = float(np.corrcoef(acc.ravel(), ml_acc.ravel())[0, 1])

    rep.add("C", "C1 accuracy surface correlates with MATLAB",
            PASS if corr > 0.85 else (WARN if corr > 0.7 else FAIL),
            f"Pearson r = {corr:.3f} over {acc.size} conditions")
    rep.add("C", "C2 cells agree within 2x binomial SE",
            PASS if within_2se >= 75 else (WARN if within_2se >= 60 else FAIL),
            f"{within_2se:.0f}% of cells within 2 SE "
            f"(mean 2 SE = +/-{2*se:.1f} pp; n_py={n_trials}, n_matlab={ml_trials})")
    rep.add("C", "C3 accuracy increases with SNR and snippet length",
            PASS if (mono_snr and mono_len) else WARN,
            f"SNR-monotone={mono_snr}, length-monotone={mono_len}")

    return {
        "snr_values": snrs.tolist(), "snippet_lengths": lens.tolist(),
        "n_trials": n_trials, "seed": seed,
        "python_accuracy": acc.tolist(), "matlab_accuracy": ml_acc.tolist(),
        "python_score": score.tolist(),
        "matlab_score": np.asarray(ml["score_matrix"], dtype=float).tolist(),
        "pearson_r": corr, "within_2se_pct": within_2se,
        "mean_se_of_difference_pp": se,
        "matlab_n_trials": ml_trials, "elapsed_s": round(elapsed, 1),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", type=Path, default=ROOT / "data" / "validation_13.sqlite")
    ap.add_argument("--skip-eval", action="store_true",
                    help="Skip tier C (the slow behavioural evaluation).")
    ap.add_argument("--trials", type=int, default=None,
                    help="Trials per condition in tier C (default: match MATLAB).")
    ap.add_argument("--json", type=Path,
                    default=ROOT / "validation" / "parity_results.json")
    args = ap.parse_args()

    if not AUDIO_DIR.exists() or not any(AUDIO_DIR.glob("*.wav")):
        print(f"ERROR: {AUDIO_DIR} has no .wav files.\n"
              "The original 13 tracks are git-ignored by design; this harness "
              "only runs on a machine that has them locally.", file=sys.stderr)
        return 2

    params = DEFAULT
    rep = Report()
    print("=" * 74)
    print("MATLAB <-> Python parity validation")
    print("=" * 74)

    out: dict = {"generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                 "params_signature": db.params_signature(params)}
    out["tier_a"] = tier_a(rep, params, args.db)
    out["tier_b"] = tier_b(rep, params)
    if not args.skip_eval:
        out["tier_c"] = tier_c(rep, params, args.db, n_trials=args.trials)
    else:
        rep.add("C", "C* behavioural parity", SKIP, "--skip-eval")

    out["checks"] = [{"tier": t, "name": n, "status": s, "detail": d}
                     for t, n, s, d in rep.rows]
    counts = rep.counts()

    print("\n" + "=" * 74)
    print("SUMMARY: " + "  ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    if counts.get(SKIP):
        print("NOTE: skipped checks are NOT passes. Tier B needs one MATLAB run;")
        print("      see validation/export_matlab_fixtures.m.")
    print("=" * 74)

    out_json = args.json if args.json.is_absolute() else Path.cwd() / args.json
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(out, indent=2))
    print(f"\nMachine-readable results -> {out_json}")
    return 0 if rep.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
