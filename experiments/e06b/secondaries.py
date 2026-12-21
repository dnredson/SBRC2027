#!/usr/bin/env python3
"""E0.6b descriptive secondaries (PROTOCOL.md section 5).  DESCRIPTIVE ONLY: no decision depends on this file.

Reuses the frozen loaders/predictions of analyze.py unchanged (same rows, same frozen models, no refitting).
Written after the confirmatory result was known; it therefore must not be used to reinterpret P1/P2.
Secondary bootstraps use the same two-stage cluster scheme with B=500 (cheaper; descriptive intervals only).
"""
import argparse
import csv
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import analyze as A  # noqa: E402
from freshbind.decision_rule import cost_np  # noqa: E402

EST = ("age_only", "te_a", "te_b", "gb_rel_b", "v0_gb_a3")
AGE_BINS = (0, 5, 15, 30, 60, 1e9)


def mae_by(d, P, key_arr, labels=None):
    out = []
    keys = np.unique(key_arr) if labels is None else labels
    for k in keys:
        m = key_arr == k
        if not m.any():
            continue
        row = dict(stratum=str(k), n=int(m.sum()))
        for e in EST:
            row["mae_" + e] = float(np.mean(np.abs(P[e][m] - d["target"][m])))
        out.append(row)
    return out


def boot_regret(d, S, true, B, n, k, periods, seed):
    A.POLICIES = tuple(S)
    runs = np.unique(d["run"])
    run_idx = {r: i for i, r in enumerate(runs)}
    rid_row = np.array([run_idx[r] for r in d["run"]])
    block_of = {run_idx[r]: d["block"][d["run"] == r][0] for r in runs}
    blocks = sorted(set(block_of.values()))
    runs_in = {b: np.array([i for i, bb in block_of.items() if bb == b]) for b in blocks}
    rng = np.random.default_rng(seed)
    res = {}
    for T in periods:
        rows_cat = np.flatnonzero(d["period_s"] == T)
        rows_cat = rows_cat[np.argsort(rid_row[rows_cat], kind="stable")]
        count = np.bincount(rid_row[rows_cat], minlength=len(runs))
        start = np.concatenate([[0], np.cumsum(count)[:-1]])
        index = (rows_cat, start, count)
        pt = A.simulate(np.arange(len(runs)), index, S, true, n, k, rng)
        bs = []
        for _ in range(B):
            db = rng.choice(blocks, len(blocks))
            draws = np.concatenate([rng.choice(runs_in[b], len(runs_in[b])) for b in db])
            bs.append(A.simulate(draws, index, S, true, n, k, rng))
        res[T] = {p: dict(point=pt[p], ci95=[float(np.quantile([x[p] for x in bs], q)) for q in (.025, .975)])
                  for p in S}
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", type=Path, nargs="+", default=[Path("results/e06b/campaign/raw")])
    ap.add_argument("--out", type=Path, default=Path("analysis/e06b/secondaries"))
    ap.add_argument("--bootstrap", type=int, default=500)
    ap.add_argument("--instances", type=int, default=30000)
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    d, _ = A.build_rows(A.load_runs(a.raw, 300))
    P = A.predictions(d)
    t_dec = (d["decision_row"] - 2) * 0.25
    age_bin = np.digitize(d["age_s"], AGE_BINS[1:-1])
    age_lab = np.array(["[%g,%g)" % (AGE_BINS[i], AGE_BINS[i + 1]) for i in range(len(AGE_BINS) - 1)])[age_bin]
    lvl45 = np.where(np.isclose(d["level"], 0.45), "level45", "other_levels")
    strata = dict(level=d["level"], level45_vs_rest=lvl45, amp_pp=d["amp_pp"], dynamics=d["dynamics"],
                  device=d["device"], period_s=d["period_s"], age_s=age_lab)
    out = {"note": "descriptive secondaries; written after the confirmatory result; no decision depends on them"}
    out["mae_strata"] = {name: mae_by(d, P, arr) for name, arr in strata.items()}
    ls = (d["dynamics"] == "level_shift")
    win = ls & (t_dec >= 150) & (t_dec < 210)
    out["level_shift_window_150_210"] = dict(window=mae_by(d, P, np.where(win, "after_shift", "x"), ["after_shift"]),
                                             rest_of_level_shift=mae_by(d, P, np.where(ls & ~win, "rest", "x"), ["rest"]))
    # state reconstruction: CPU-GB vs persistence (error on u(t_dec))
    out["cpu_reconstruction_mae_pp"] = {str(T): dict(
        persistence=float(np.mean(np.abs(d["last_cpu"] - d["cpu_dec"])[d["period_s"] == T])),
        cpu_gb_rel_b=float(np.mean(np.abs(P["cpu_gb_rel_b"] - d["cpu_dec"])[d["period_s"] == T])))
        for T in (1, 5, 15, 30)}
    # calibration table (binned predicted vs observed) for the figure
    cal = []
    for e in EST:
        q = np.quantile(P[e], np.linspace(0, 1, 21))
        b = np.clip(np.searchsorted(q, P[e], side="right") - 1, 0, 19)
        for i in range(20):
            m = b == i
            if m.any():
                cal.append(dict(estimator=e, bin=i, n=int(m.sum()), pred_mean=float(P[e][m].mean()),
                                obs_mean=float(d["target"][m].mean())))
    with open(a.out / "calibration_bins.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(cal[0]))
        w.writeheader()
        w.writerows(cal)
    # decision secondaries: k=2, pessimistic rule (cost(last + r_hat)), 5 s already in primary output
    S, true = A.policy_scores(d, P)
    S = {p: S[p] for p in ("oracle", "last_value", "unc_te_a", "unc_te_b", "cpu_gb", "cpu_unc_te_b")}
    S["pess_te_b"] = cost_np(np.clip(d["last_cpu"] + P["te_b"], -100, 200))
    S["pess_te_a"] = cost_np(np.clip(d["last_cpu"] + P["te_a"], -100, 200))
    S["pess_cpu_gb_te_b"] = cost_np(np.clip(P["cpu_gb_rel_b"] + P["te_b"], -100, 200))
    out["regret_k3_incl_pessimistic"] = boot_regret(d, S, true, a.bootstrap, a.instances, 3, (5, 15, 30), 9001)
    out["regret_k2"] = boot_regret(d, S, true, a.bootstrap, a.instances, 2, (5, 15, 30), 9002)
    out["settings"] = dict(bootstrap_replicates=a.bootstrap, instances=a.instances,
                           analyze_sha256=__import__("hashlib").sha256(Path(A.__file__).read_bytes()).hexdigest())
    (a.out / "secondaries.json").write_text(json.dumps(out, indent=1, default=str))
    print("ok")


if __name__ == "__main__":
    main()
