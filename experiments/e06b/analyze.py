"""E0.6b confirmatory analysis (written and committed BEFORE any E0.6b data was collected).

Follows experiments/e06b/PROTOCOL.md exactly:
  * frozen candidates from models/freshbind-v1 (+ v0 references), no refitting of any kind;
  * P2 (estimation): per-run MAE -> mean per block (device x level, 12 blocks); paired
    differences vs Age-only v1; Wilcoxon (exact, two-sided) on the 12 blocks, Holm over
    {TE-A, TE-B, GB-rel-B}; margins checked on the POINT estimate plus Holm p < 0.05;
  * P1 (decision): offline binding simulation with decision rule v2 (freshbind/decision_rule.py);
    uncertainty by a TWO-STAGE CLUSTER BOOTSTRAP (blocks, then runs within block, then the
    decision instances are regenerated from the resampled runs), so instances that reuse the
    same physical traces are never treated as independent replicates.
"""
import argparse
import csv
import io
import json
import pickle
import sys
from pathlib import Path

import numpy as np
from scipy.stats import wilcoxon

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "experiments" / "e06a"))
from features import trace_rows  # noqa: E402
from evaluate_dev import REL_A, REL_B  # noqa: E402
from freshbind.decision_rule import cost_np, score_np  # noqa: E402
from freshbind.dfunction import LAGS_S  # noqa: E402
from freshbind.portable_hgb import PortableHGB  # noqa: E402

V1 = ROOT / "models" / "freshbind-v1"
V0 = ROOT / "models" / "freshbind-v0"
ADD = ROOT / "models" / "freshbind-v0-addendum"
ESTIMATORS = ("te_a", "te_b", "gb_rel_b")
BINS = (0, 2, 5, 10, 20, 40, 60, 100.01)


# ------------------------------------------------------------------ data
def read_run(path):
    meta = end = None
    rows = []
    for line in open(path):
        if line.startswith("#META"):
            meta = json.loads(line[6:])
        elif line.startswith("#END"):
            end = json.loads(line[5:])
        elif not line.startswith("elapsed_s"):
            rows.append(line)
    arr = np.loadtxt(io.StringIO("".join(rows)), delimiter=",", usecols=(0, 2, 3)) if rows else np.empty((0, 3))
    return meta, end, arr


def load_runs(raw_dirs, seconds, mock_e05=False):
    runs = []
    for k, raw in enumerate(raw_dirs):
        for path in sorted(Path(raw).glob("*/*.csv")):
            meta, end, arr = read_run(path)
            device = meta.get("device") or path.parent.name
            info = dict(run=path.stem + ("-rerun" if k else ""), rerun=bool(k), device=device,
                        dynamics=meta["profile"], level=float(meta["mean"]), amp_pp=float(meta.get("amp_pp", 0.0)),
                        samples=len(arr), complete=(end is not None and len(arr) == seconds * 4))
            if len(arr):
                info.update(observed_mean=float(np.nanmean(arr[:, 1])), schedule_mean=float(arr[:, 2].mean()),
                            nan_samples=int(np.isnan(arr[:, 1]).sum()))
                info["diff_pp"] = info["observed_mean"] - info["schedule_mean"]
            thr = (meta.get("throttled_initial"), (end or {}).get("throttled_final"))
            info["throttled"] = "%s/%s" % thr
            info["valid"] = bool(info["complete"] and abs(info.get("diff_pp", 99)) <= 5 and info.get("nan_samples", 1) == 0
                                 and all(x in (None, "0x0") for x in thr))
            info["block"] = "%s-%d" % (device, round(100 * info["level"]))
            runs.append((info, arr))
    # a valid re-run replaces its invalid original; otherwise the original is kept (and stays invalid)
    by = {}
    for info, arr in runs:
        by.setdefault(info["run"].replace("-rerun", ""), []).append((info, arr))
    return by


def build_rows(by_run):
    rng = np.random.default_rng(0)
    parts, table = [], []
    for base, items in sorted(by_run.items()):
        chosen = next(((i, a) for i, a in items if i["rerun"] and i["valid"]), None) or items[0]
        info, arr = chosen
        info["used_for_primary"] = bool(info["valid"])
        table.append(info)
        if not info["valid"] or not np.all(np.diff(arr[:, 0]) > 0):
            continue
        r = trace_rows(arr[:, 0], arr[:, 1], dict(run=info["run"], device=info["device"], block=info["block"],
                                                    dynamics=info["dynamics"], level=info["level"],
                                                    amp_pp=info["amp_pp"]), rng, 10 ** 9)
        parts.append(r)
    data = {k: np.concatenate([p[k] for p in parts]) for k in parts[0]}
    return data, table


# ------------------------------------------------------------------ frozen predictions
def te_b_vec(d):
    """dfunction.predict semantics on the uint8-quantised 120 s curve (7-byte payload)."""
    L = np.array(LAGS_S)
    D = np.column_stack([d["b120_D%g" % l] for l in LAGS_S])
    D = np.where(np.isfinite(D), np.round(np.clip(D, 0, 127) * 2) / 2, np.nan)       # uint8, 0.5 pp steps
    age = d["age_s"]
    out = np.full(len(age), np.nan)
    full = np.isfinite(D).all(1)
    if full.any():
        a, Df = age[full], D[full]
        res = np.where(a >= L[-1], Df[:, -1], 0.0)
        res = np.where(a <= L[0], Df[:, 0] * np.maximum(a, 0) / L[0], res)
        for j in range(len(L) - 1):
            m = (a > L[j]) & (a <= L[j + 1])
            res = np.where(m, Df[:, j] + (Df[:, j + 1] - Df[:, j]) * (a - L[j]) / (L[j + 1] - L[j]), res)
        out[full] = res
    from freshbind.dfunction import predict
    for i in np.flatnonzero(~full):
        p = predict([None if np.isnan(v) else float(v) for v in D[i]], float(age[i]))
        out[i] = np.nan if p is None else p
    return out


def predictions(d):
    spec = json.loads((V1 / "age_only.json").read_text())
    age = d["age_s"]
    P = {"age_only": np.clip(spec["intercept"] + spec["coef"][0] * age + spec["coef"][1] * np.log1p(age)
                             + spec["coef"][2] * np.sqrt(age), 0, 100)}
    T = d["period_s"]
    r = np.clip(age / T, 0, None)
    f = np.where(r <= 1, r, np.minimum(np.sqrt(r), 2.0))
    P["te_a"] = np.minimum(100, np.where(np.isfinite(d["a_D1"]), d["a_D1"] * f, P["age_only"]))
    teb = te_b_vec(d)
    P["te_b"] = np.minimum(100, np.where(np.isfinite(teb), teb, P["age_only"]))
    check = np.random.default_rng(1).choice(len(age), min(2000, len(age)), replace=False)
    for name, cols, offset in (("gb_rel_b", REL_A + REL_B, None), ("gb_rel_a", REL_A, None),
                               ("cpu_gb_rel_b", REL_A + REL_B, "last_cpu")):
        m = pickle.loads((V1 / (name + ".pkl")).read_bytes())
        X = np.column_stack([d[c] for c in cols])
        P[name] = np.clip(m.predict(X) + (d[offset] if offset else 0), 0, 100)
        port = PortableHGB((V1 / (name + ".portable.json")).read_text())
        diff = max(abs(port.predict_one({c: float(d[c][i]) for c in cols + ([offset] if offset else [])}) - P[name][i])
                   for i in check)
        assert diff < 1e-6, (name, diff)
    gb_a3 = pickle.loads((V0 / "freshbind-ml-gb-a3.pkl").read_bytes())
    P["v0_gb_a3"] = np.clip(gb_a3.predict(np.column_stack((age, d["last_cpu"]))), 0, 100)
    ridge = pickle.loads((ADD / "reference-age-ridge.pkl").read_bytes())
    P["v0_age_only"] = np.clip(ridge.predict(np.column_stack((age, np.log1p(age), np.sqrt(age)))), 0, 100)
    P["constant"] = np.full(len(age), json.loads((ADD / "reference-constant.json").read_text())["value"])
    return P


# ------------------------------------------------------------------ P2
def holm(p):
    p = np.asarray(p, float)
    order = np.argsort(p)
    adj = np.empty(len(p))
    run = 0.0
    for k, i in enumerate(order):
        run = max(run, (len(p) - k) * p[i])
        adj[i] = min(1.0, run)
    return adj


def p2(d, P, out):
    runs = np.unique(d["run"])
    per_run = []
    for r in runs:
        m = d["run"] == r
        row = dict(run=r, block=d["block"][m][0], device=d["device"][m][0], level=float(d["level"][m][0]),
                   dynamics=d["dynamics"][m][0], amp_pp=float(d["amp_pp"][m][0]))
        for k, v in P.items():
            row["mae_" + k] = float(np.abs(v[m] - d["target"][m]).mean())
        per_run.append(row)
    blocks = sorted({r["block"] for r in per_run})
    bm = {b: {k: float(np.mean([r["mae_" + k] for r in per_run if r["block"] == b])) for k in P} for b in blocks}
    res, pvals = {}, []
    rng = np.random.default_rng(7)
    for k in ESTIMATORS:
        diffs = np.array([bm[b][k] - bm[b]["age_only"] for b in blocks])
        p = wilcoxon(diffs).pvalue if np.any(diffs != 0) else 1.0
        boot = [rng.choice(diffs, len(diffs)).mean() for _ in range(5000)]
        res[k] = dict(mean_diff_pp=float(diffs.mean()), blocks_better=int((diffs < 0).sum()), blocks=len(blocks),
                      wilcoxon_p=float(p), block_bootstrap_ci95=[float(np.quantile(boot, .025)), float(np.quantile(boot, .975))],
                      diffs={b: float(x) for b, x in zip(blocks, diffs)})
        pvals.append(p)
    for k, ph in zip(ESTIMATORS, holm(pvals)):
        res[k]["holm_p"] = float(ph)
        res[k]["pass"] = bool(res[k]["mean_diff_pp"] <= -1.5 and res[k]["blocks_better"] >= 10 and ph < 0.05)
    ece = {}
    for k in ("te_a", "te_b", "gb_rel_b", "age_only", "v0_gb_a3"):
        tot = 0.0
        for lo, hi in zip(BINS[:-1], BINS[1:]):
            m = (P[k] >= lo) & (P[k] < hi)
            if m.any():
                tot += m.sum() * abs(P[k][m].mean() - d["target"][m].mean())
        ece[k] = float(tot / len(d["target"]))
    res["ece_pp"] = ece
    res["calibration_pass"] = {k: bool(ece[k] <= 2.0) for k in ("te_b", "gb_rel_b")}
    res["P2_pass"] = bool(res["te_b"]["pass"])
    with open(out / "p2_per_run.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(per_run[0]))
        w.writeheader()
        w.writerows(per_run)
    return res, per_run


# ------------------------------------------------------------------ P1
POLICIES = ("oracle", "last_value", "unc_age", "unc_te_a", "unc_te_b", "unc_gb_rel_b", "cpu_gb", "cpu_unc_te_b",
            "unc_v0_gb_a3")


def policy_scores(d, P):
    last = d["last_cpu"]
    S = dict(oracle=cost_np(np.clip(d["cpu_dec"], 0, 100)), last_value=cost_np(last),
             unc_age=score_np(last, P["age_only"]), unc_te_a=score_np(last, P["te_a"]),
             unc_te_b=score_np(last, P["te_b"]), unc_gb_rel_b=score_np(last, P["gb_rel_b"]),
             cpu_gb=cost_np(P["cpu_gb_rel_b"]), cpu_unc_te_b=score_np(P["cpu_gb_rel_b"], P["te_b"]),
             unc_v0_gb_a3=score_np(last, P["v0_gb_a3"]))
    true = S["oracle"]
    return S, true


def simulate(run_draws, index, S, true, n, k, rng, debug=None):
    """run_draws: run ids with multiplicity (bootstrap).  Each instance uses k draws of DISTINCT runs and one
    uniformly drawn decision row of each (rows of the period under study).  index = (rows_cat, start, count)."""
    rows_cat, start, count = index
    rid = np.empty((0, k), dtype=np.int64)
    while len(rid) < n:
        cand = run_draws[rng.integers(0, len(run_draws), (2 * n, k))]
        ok = np.ones(len(cand), bool)
        for a in range(k):
            for b in range(a + 1, k):
                ok &= cand[:, a] != cand[:, b]
        rid = np.concatenate([rid, cand[ok]])[:n]
    picks = rows_cat[start[rid] + (rng.random(rid.shape) * count[rid]).astype(np.int64)]
    if debug is not None:
        debug.update(rid=rid, picks=picks)
    tc = true[picks]
    oracle = tc.min(1).mean()
    idx = np.arange(n)
    return {p: float(tc[idx, S[p][picks].argmin(1)].mean() / oracle - 1) for p in POLICIES}


def p1(d, P, out, B, n, k=3, periods=(5, 15, 30), seed=2706):
    S, true = policy_scores(d, P)
    runs = np.unique(d["run"])
    run_idx = {r: i for i, r in enumerate(runs)}
    rid_row = np.array([run_idx[r] for r in d["run"]])
    block_of = {run_idx[r]: d["block"][d["run"] == r][0] for r in runs}
    blocks = sorted(set(block_of.values()))
    runs_in = {b: np.array([i for i, bb in block_of.items() if bb == b]) for b in blocks}
    res = {}
    rng = np.random.default_rng(seed)
    for T in periods:
        mT = d["period_s"] == T
        rows_cat = np.flatnonzero(mT)
        rows_cat = rows_cat[np.argsort(rid_row[rows_cat], kind="stable")]
        count = np.bincount(rid_row[rows_cat], minlength=len(runs))
        start = np.concatenate([[0], np.cumsum(count)[:-1]])
        assert np.all(count > 0)
        index = (rows_cat, start, count)
        point = simulate(np.arange(len(runs)), index, S, true, n, k, rng)
        boots = []
        for _ in range(B):
            draw_blocks = rng.choice(blocks, len(blocks))
            draws = np.concatenate([rng.choice(runs_in[b], len(runs_in[b])) for b in draw_blocks])
            boots.append(simulate(draws, index, S, true, n, k, rng))
        res[T] = dict(point=point, boot=boots)
    # reductions and decisions
    def red(reg, a, b):
        return 1 - reg[a] / reg[b] if reg[b] > 0 else float("nan")
    summary = {}
    for name, a, b, margin in (("a_cpu_unc_te_b_vs_cpu_gb", "cpu_unc_te_b", "cpu_gb", 0.10),
                               ("b_unc_te_b_vs_last_value", "unc_te_b", "last_value", 0.20),
                               ("b_unc_te_a_vs_last_value", "unc_te_a", "last_value", 0.20)):
        comp = {}
        for T in periods:
            pt = red(res[T]["point"], a, b)
            bs = np.array([red(x, a, b) for x in res[T]["boot"]])
            comp[T] = dict(point=float(pt), ci90_low_one_sided95=float(np.quantile(bs, .05)),
                           ci95=[float(np.quantile(bs, .025)), float(np.quantile(bs, .975))],
                           p_one_sided=float((np.sum(bs <= 0) + 1) / (len(bs) + 1)),
                           meets_margin_point=bool(pt >= margin),
                           strong_margin_lower_bound=bool(np.quantile(bs, .05) >= margin))
        p_iu = max(comp[T]["p_one_sided"] for T in (15, 30))          # intersection-union over 15 and 30 s
        summary[name] = dict(margin=margin, by_interval=comp, p_iu_15_30=p_iu,
                             points_meet_margin_15_30=bool(comp[15]["meets_margin_point"] and comp[30]["meets_margin_point"]))
    hb = holm([summary["b_unc_te_b_vs_last_value"]["p_iu_15_30"], summary["b_unc_te_a_vs_last_value"]["p_iu_15_30"]])
    summary["b_unc_te_b_vs_last_value"]["holm_p"], summary["b_unc_te_a_vs_last_value"]["holm_p"] = float(hb[0]), float(hb[1])
    a = summary["a_cpu_unc_te_b_vs_cpu_gb"]
    a_pass = a["points_meet_margin_15_30"] and a["p_iu_15_30"] < 0.05
    b_pass = any(summary[x]["points_meet_margin_15_30"] and summary[x]["holm_p"] < 0.05
                 for x in ("b_unc_te_b_vs_last_value", "b_unc_te_a_vs_last_value"))
    summary["P1a_pass"], summary["P1b_pass"], summary["P1_pass"] = bool(a_pass), bool(b_pass), bool(a_pass and b_pass)
    summary["regret_point"] = {T: res[T]["point"] for T in periods}
    summary["regret_ci95"] = {T: {p: [float(np.quantile([x[p] for x in res[T]["boot"]], q)) for q in (.025, .975)]
                                  for p in POLICIES} for T in periods}
    summary["settings"] = dict(k=k, instances=n, bootstrap_replicates=B, rule="freshbind/decision_rule.py v2",
                               bootstrap="two-stage cluster (blocks, then runs within block); instances regenerated")
    return summary


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", type=Path, nargs="+", default=[Path("results/e06b/campaign/raw")],
                    help="campaign raw dir, then optional re-run dirs")
    ap.add_argument("--out", type=Path, default=Path("analysis/e06b"))
    ap.add_argument("--seconds", type=int, default=300)
    ap.add_argument("--bootstrap", type=int, default=2000)
    ap.add_argument("--instances", type=int, default=30000)
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    by_run = load_runs(a.raw, a.seconds)
    d, table = build_rows(by_run)
    with open(a.out / "runs.csv", "w", newline="") as f:
        keys = sorted({k for t in table for k in t})
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(table)
    P = predictions(d)
    res2, _ = p2(d, P, a.out)
    res1 = p1(d, P, a.out, a.bootstrap, a.instances)
    decision = ("P1 and P2 pass: uncertainty policies become primary E1 strategies" if res1["P1_pass"] and res2["P2_pass"]
                else "P1 pass, P2 fail: decision-useful but estimator margin not met (see PROTOCOL.md)" if res1["P1_pass"]
                else "P1 fail, P2 pass: estimable but not shown decision-useful (see PROTOCOL.md)" if res2["P2_pass"]
                else "P1 and P2 fail: stop integrating the estimators into binding (see PROTOCOL.md)")
    out = dict(runs_total=len(table), runs_valid=int(sum(t["valid"] for t in table)), rows=int(len(d["target"])),
               P2=res2, P1=res1, decision=decision)
    (a.out / "confirmatory_summary.json").write_text(json.dumps(out, indent=1, default=str))
    print(json.dumps(dict(P1_pass=res1["P1_pass"], P1a=res1["P1a_pass"], P1b=res1["P1b_pass"], P2_pass=res2["P2_pass"],
                          decision=decision), indent=1))


if __name__ == "__main__":
    main()
