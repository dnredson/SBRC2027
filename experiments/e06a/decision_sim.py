"""Offline binding simulation on physical traces (exploratory, E0.6a).

Each decision instance draws k nodes = k decision rows from distinct E0.5 runs with
distinct exogenous schedules and the same monitoring interval (phases differ, so
ages differ).  For each node the policy knows only causal information (last value,
age, features) and the OUT-OF-FOLD predictions of a scheme; the true utilisation
at decision time is used only to score the choice.

Service cost of a node with utilisation u: c(u) = 1 / (1 - min(u, 95)/100)
(convex, M/M/1-like, identical speed for every node to isolate the information
effect).  Policies:
  last_value         argmin c(last)
  unc_<model>        argmin E[c(U)], U ~ Laplace(last, b = r_hat) clipped to [0, 100]
  pess_<model>       argmin c(last + r_hat)               (current testbed rule)
  cpu_<model>        argmin c(cpu_hat)                    (direct state reconstruction)
  random, oracle     references
Metric: regret = mean true cost of the choice / mean true cost of the oracle - 1.
"""
import argparse
import csv
import json
from pathlib import Path

import numpy as np

RISK = ["age_only", "te_A", "te_B", "gb_v1A_rel", "gb_v1B_rel", "gb_v1B_abs"]
CPU = ["gb_v1A_rel", "gb_v1B_rel", "local_trend", "msg_trend"]
QUAD = np.linspace(-6, 6, 241)           # Laplace(0,1) quadrature grid
QW = 0.5 * np.exp(-np.abs(QUAD))
QW /= QW.sum()


def cost(u):
    return 1.0 / (1.0 - np.minimum(np.clip(u, 0, 100), 95.0) / 100.0)


def expected_cost(last, r):
    b = np.maximum(r, 1e-3)[:, None]
    u = np.clip(last[:, None] + b * QUAD[None, :], 0, 100)
    return (cost(u) * QW[None, :]).sum(1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dev", type=Path, default=Path("results/e06a/dev.npz"))
    ap.add_argument("--oof", type=Path, default=Path("results/e06a/eval/loso.npz"))
    ap.add_argument("--out", type=Path, default=Path("analysis/e06a/decision_sim"))
    ap.add_argument("--k", type=int, nargs="*", default=[2, 3])
    ap.add_argument("--instances", type=int, default=30000)
    ap.add_argument("--include-v0", action="store_true")
    ap.add_argument("--rule", choices=("v1", "v2"), default="v1",
                    help="v1: E0.6a rule (cap 95 %%, clipped Laplace); v2: freshbind/decision_rule.py (monotone)")
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    with np.load(a.dev) as z:
        d = dict(z)
    with np.load(a.oof) as z:
        oof = dict(z)
    e05 = d["dataset"] == "e05"
    idx_all = np.flatnonzero(e05)
    sched = np.array(["%s|%s|%s" % (p, l, s) for p, l, s in zip(d["profile"], d["level"], d["seed"])])
    rng = np.random.default_rng(2112)
    global cost, expected_cost
    if a.rule == "v2":
        import sys as _s
        _s.path.insert(0, str(Path(__file__).resolve().parents[2]))
        from freshbind.decision_rule import cost_np, score_np
        cost = lambda u: cost_np(np.clip(u, 0, 100))                       # noqa: E731  true / point cost
        expected_cost = lambda c, r: score_np(c, r)                         # noqa: E731
    rows = []
    scheme = a.oof.stem
    for k in a.k:
        for q in (1, 5, 15, 30):
            pool = idx_all[d["period_s"][idx_all] == q]
            picks = []
            while len(picks) < a.instances:
                cand = rng.choice(pool, k)
                if len(set(d["run"][cand])) == k and len(set(sched[cand])) == k:
                    picks.append(cand)
            P = np.array(picks)                                    # (n, k)
            truth = cost(d["cpu_dec"][P])
            oracle = truth.min(1)
            res = {}

            def score(choice):
                chosen = truth[np.arange(len(P)), choice]
                return dict(regret=float(chosen.mean() / oracle.mean() - 1),
                            wrong=float(np.mean(chosen > oracle + 1e-12)))
            res["oracle"] = score(truth.argmin(1))
            res["random"] = score(rng.integers(0, k, len(P)))
            last = d["last_cpu"][P]
            res["last_value"] = score(cost(last).argmin(1))
            for m in RISK:
                r = oof["risk_" + m][P]
                ec = expected_cost(last.ravel(), r.ravel()).reshape(P.shape)
                res["unc_" + m] = score(ec.argmin(1))
                res["pess_" + m] = score(cost(last + r).argmin(1))
            if a.include_v0:
                for m in ("v0_gb_a3", "v0_age_only", "v0_fb_stat"):
                    r = d[m][P]
                    ec = expected_cost(last.ravel(), r.ravel()).reshape(P.shape)
                    res["unc_" + m] = score(ec.argmin(1))
            for m in CPU:
                c = oof["cpu_" + m][P]
                res["cpu_" + m] = score(cost(c).argmin(1))
            # hypothesis: reconstructed state as centre + estimated uncertainty as scale
            # (r_hat estimates |U - last|, not |U - cpu_hat|: an approximation, flagged as such)
            for cm, rm in (("gb_v1B_rel", "te_B"), ("gb_v1B_rel", "gb_v1B_rel")):
                c, r = oof["cpu_" + cm][P], oof["risk_" + rm][P]
                ec = expected_cost(c.ravel(), r.ravel()).reshape(P.shape)
                res["cpuunc_%s+%s" % (cm, rm)] = score(ec.argmin(1))
            for pol, v in res.items():
                rows.append(dict(scheme=scheme, k=k, period_s=q, policy=pol, **v))
    with open(a.out / ("%s%s.csv" % (scheme, "" if a.rule == "v1" else "-rule_v2")), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    for k in a.k:
        print("k=%d" % k)
        pols = [r["policy"] for r in rows if r["k"] == k and r["period_s"] == 1]
        print("%-22s" % "policy" + "".join("%11s" % ("T=%ds" % q) for q in (1, 5, 15, 30)))
        for p in pols:
            print("%-22s" % p + "".join("%10.1f%%" % (100 * next(r["regret"] for r in rows if r["k"] == k and
                                                                     r["period_s"] == q and r["policy"] == p))
                                        for q in (1, 5, 15, 30)))


if __name__ == "__main__":
    main()
