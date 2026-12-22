"""EXPLORATORY sensitivity reanalysis with the frozen calibrated service models (models/service-v1).

Never replaces any registered result.  The frozen E0.6b, Aira-replay and refresh-pilot outputs are untouched;
this script recomputes the same quantities with the calibrated cost
    cost_n(u) = net_n + s_hat_n(u)                (ms; M1 models: the load mechanism of those campaigns)
next to the historical v2 cost, and FLAGS (counts) every evaluation outside the calibrated domain:
signal outside the observed step-median range, demand other than 1,300 points, and the fact that all three
sources have NON-stationary load while the calibration used stationary steps.  Physical latency of routes that
were not executed is not reconstructed: everything here is modelled cost.

Parts
  e06b   P1 decision simulation (same k = 3, instances, periods; point estimates).  Two draw schemes:
         'mixed' (the registered one: any 3 distinct runs, i.e. devices may differ) and 'same_device' (3 runs of
         one device; the original question of identical nodes differing only in load).
  replay Aira's rank screen (experiments/adaptive/refresh_screen.py, `screen`), 1,300 points only; the
         capped-cost variant is not applicable (the calibrated cost is bounded) and is skipped.
  pilot  refresh pilot modelled regret at each decision with the truth CPU (D4-corrected, as registered).

Usage: reanalysis.py --models models/service-v1/service_models.json --out analysis/service-calibration/reanalysis
       [--parts e06b,replay,pilot] [--instances 30000]
"""
import argparse
import bisect
import collections
import importlib.util
import json
import os
import statistics
import sys
import tarfile
import tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from freshbind.decision_rule import cost_np, cost as c_v2  # noqa: E402

DEV = {"ros": "mist-ros", "jetson": "fog-jetson", "luffyub": "cloud-luffyub"}


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(Path(path).parent))
    spec.loader.exec_module(mod)
    return mod


class SHat(object):
    def __init__(self, frozen, mech="M1"):
        self.f = {d: frozen["%s/%s" % (d, mech)] for d in DEV.values()}

    def service(self, dev, u):
        f = self.f[dev]
        u = np.asarray(u, float)
        if f["chosen"] == "const":
            return np.full(u.shape, f["model"]["const"]["c"])
        m = f["model"]["pwl"]
        return m["a"] + m["b1"] * np.minimum(u, m["u0"]) + m["b2"] * np.maximum(0.0, u - m["u0"])

    def cost(self, dev, u):
        return self.f[dev]["net_ms"] + self.service(dev, u)

    def outside(self, dev, u):
        lo, hi = self.f[dev]["model"]["domain_u"]
        u = np.asarray(u, float)
        return int(np.sum((u < lo - 1e-9) | (u > hi + 1e-9)))

    def score(self, dev, center, r, n=801, half_width=12.0):
        """E[s_hat(center + r Z)], Z ~ Laplace(0,1): the calibrated analogue of score_np (same quadrature)."""
        z = np.linspace(-half_width, half_width, n)
        w = np.exp(-np.abs(z))
        w /= w.sum()
        c = np.asarray(center, float)
        r = np.maximum(np.asarray(r, float), 0.0)
        out = np.empty(c.shape)
        for i in range(0, len(c), 20000):
            sl = slice(i, i + 20000)
            out[sl] = (self.service(dev, c[sl, None] + r[sl, None] * z[None, :]) * w[None, :]).sum(1)
        return out


# ------------------------------------------------------------------ E0.6b
def part_e06b(sh, instances, out):
    E = load_module("e06b_analyze", ROOT / "experiments" / "e06b" / "analyze.py")
    by_run = E.load_runs([ROOT / "results" / "e06b" / "campaign" / "raw"], 300)
    d, _ = E.build_rows(by_run)
    P = E.predictions(d)
    dev = np.array([DEV.get(x, x) for x in d["device"]])
    last = d["last_cpu"]
    centers = dict(last_value=(last, None), unc_age=(last, P["age_only"]), unc_te_a=(last, P["te_a"]),
                   unc_te_b=(last, P["te_b"]), unc_gb_rel_b=(last, P["gb_rel_b"]), cpu_gb=(P["cpu_gb_rel_b"], None),
                   cpu_unc_te_b=(P["cpu_gb_rel_b"], P["te_b"]), unc_v0_gb_a3=(last, P["v0_gb_a3"]))
    S = {}
    true = np.empty(len(last))
    for name in centers:
        S[name] = np.empty(len(last))
    flags = {}
    for dv in sorted(set(dev)):
        m = dev == dv
        u_true = np.clip(d["cpu_dec"][m], 0, 100)
        true[m] = sh.service(dv, u_true)
        flags[dv] = dict(rows=int(m.sum()), true_cpu_outside_domain=sh.outside(dv, u_true),
                         last_cpu_outside_domain=sh.outside(dv, np.clip(last[m], 0, 100)))
        for name, (c, r) in centers.items():
            S[name][m] = sh.service(dv, c[m]) if r is None else sh.score(dv, c[m], r[m])
    S["oracle"] = true
    Sv2, truev2 = E.policy_scores(d, P)
    runs = np.unique(d["run"])
    run_idx = {r: i for i, r in enumerate(runs)}
    rid_row = np.array([run_idx[r] for r in d["run"]])
    run_dev = {run_idx[r]: dev[d["run"] == r][0] for r in runs}
    res = {}
    for T in (5, 15, 30):
        mT = d["period_s"] == T
        rows_cat = np.flatnonzero(mT)
        rows_cat = rows_cat[np.argsort(rid_row[rows_cat], kind="stable")]
        count = np.bincount(rid_row[rows_cat], minlength=len(runs))
        start = np.concatenate([[0], np.cumsum(count)[:-1]])
        index = (rows_cat, start, count)
        rT = {}
        for label, (SS, tt) in (("v2", (Sv2, truev2)), ("calibrated", (S, true))):
            rng = np.random.default_rng(2706)
            rT[label] = dict(mixed=E.simulate(np.arange(len(runs)), index, SS, tt, instances, 3, rng))
            same = {}
            for dv in sorted(set(run_dev.values())):
                draws = np.array([i for i, x in run_dev.items() if x == dv])
                if len(draws) >= 3:
                    same[dv] = E.simulate(draws, index, SS, tt, instances, 3, np.random.default_rng(2706))
            rT[label]["same_device"] = same
        res[T] = rT
    spread = {dv: dict(service_at_0=float(sh.service(dv, np.array([0.0]))[0]),
                       service_at_100=float(sh.service(dv, np.array([100.0]))[0]),
                       chosen=sh.f[dv]["chosen"]) for dv in DEV.values()}
    o = dict(note="exploratory sensitivity; frozen analysis/e06b/confirmatory_summary.json unchanged",
             relative_regret=res, domain_flags=flags, calibrated_service_range=spread,
             non_stationary_source=True, policies=sorted(S))
    (out / "e06b_sensitivity.json").write_text(json.dumps(o, indent=1, default=float))
    return o


# ------------------------------------------------------------------ Aira replay
def part_replay(sh, out):
    Rm = load_module("refresh_screen_mod", ROOT / "experiments" / "adaptive" / "refresh_screen.py")
    names = [DEV[n] for n in Rm.NODES]
    cpu = Rm.load(ROOT / Rm.ARCHIVE)
    curve = Rm.curves(cpu)
    rows = {}
    for label in ("v2", "calibrated"):
        if label == "calibrated":
            def cost(u, points, cap=False):
                assert points == 1300, "calibrated only for 1,300 points"
                u = np.clip(u, 0., 100.)
                outc = np.empty(u.shape)
                for j, n in enumerate(names):
                    outc[..., j] = sh.cost(n, u[..., j])
                return outc
            Rm.cost = cost
        acc = []
        for seed in Rm.SEEDS:
            for period in (5, 15, 30):
                for r in Rm.screen(cpu, curve, seed, period, 1300):
                    acc.append({k: (float(v) if isinstance(v, (np.floating, np.integer)) else v) for k, v in r.items()})
        rows[label] = acc
    # summary: mean over seeds of net_saved_ms and perfect_free_upper_ms per (T, probe, quota, score)
    summ = {}
    for label, acc in rows.items():
        g = collections.defaultdict(list)
        for r in acc:
            g[(r["T_s"], r["probe_ms"], r["quota"], r["score"])].append(r)
        summ[label] = [dict(T_s=k[0], probe_ms=k[1], quota=k[2], score=k[3], seeds=len(v),
                            net_saved_ms=statistics.mean(x["net_saved_ms"] for x in v),
                            perfect_free_upper_ms=statistics.mean(x["perfect_free_upper_ms"] for x in v),
                            switches=statistics.mean(x["switches"] for x in v))
                       for k, v in sorted(g.items())]
    o = dict(note="exploratory sensitivity; 1,300 points only; frozen replay outputs unchanged", summary=summ,
             non_stationary_source=True)
    (out / "replay_sensitivity.json").write_text(json.dumps(o, indent=1))
    return o


# ------------------------------------------------------------------ refresh pilot
def part_pilot(sh, out):
    RA = load_module("refresh_pilot_analyze", ROOT / "experiments" / "refresh_pilot" / "analyze.py")
    tmp = tempfile.mkdtemp(prefix="pilot-")
    with tarfile.open(ROOT / "data" / "refresh-pilot" / "freshbind-refresh-pilot-raw.tar.gz") as t:
        t.extractall(tmp, filter="data") if sys.version_info >= (3, 12) else t.extractall(tmp)
    base = Path(tmp) / "refresh-pilot"
    clock = RA.Clock(RA.load_clock(str(base / "clock_monitor.jsonl")))
    frozen = {r["run_id"]: r for r in json.load(open(ROOT / "analysis" / "refresh-pilot" / "refresh_summary.json"))["runs"]}
    runs = []
    outside = collections.Counter()
    for rd in sorted((base / "campaign").iterdir()):
        if not (rd / "run.json").exists():
            continue
        run = json.load(open(rd / "run.json"))["run"]
        nodes = {n["name"]: n for n in json.load(open(rd / "nodes.json"))}
        truth = {}
        for p in (rd / "truth").glob("truth-*.jsonl"):
            rows = sorted((json.loads(l) for l in open(p)), key=lambda r: r["ts"])
            if rows:
                n = rows[0]["node"]
                adj = [r["ts"] - ((clock.offset(n, r["ts"]) or 0.0)) for r in rows]
                truth[n] = (adj, [r["cpu"] for r in rows])
        reg_v2, reg_s = [], []
        for line in open(rd / "decisions.jsonl"):
            r = json.loads(line)
            if r.get("demand") != "low" or not all(n in truth for n in nodes):
                continue
            cv, cs = {}, {}
            for n, v in nodes.items():
                ts, cpu = truth[n]
                i = bisect.bisect_right(ts, r["t_decision_start"]) - 1
                if i < 0:
                    break
                cv[n] = v["rtt_ms"] + 1300 * v["us_per_point"] / 1000.0 * c_v2(cpu[i])
                cs[n] = float(sh.cost(n, np.array([cpu[i]]))[0])
                outside[n] += sh.outside(n, [cpu[i]])
            if len(cv) == len(nodes):
                reg_v2.append(cv[r["node"]] - min(cv.values()))
                reg_s.append(cs[r["node"]] - min(cs.values()))
        fr = frozen.get(run["run_id"], {}).get("modelled_regret_true_cpu_ms_clockcorr", {})
        runs.append(dict(run_id=run["run_id"], block=run.get("block"), refresh=run.get("refresh"),
                         n=len(reg_v2), regret_v2_ms=statistics.mean(reg_v2) if reg_v2 else None,
                         frozen_regret_v2_ms=fr.get("mean"), regret_calibrated_ms=statistics.mean(reg_s) if reg_s else None))
    o = dict(note="exploratory sensitivity; regret is MODELLED cost with the truth CPU at decision (D4-corrected); "
                  "frozen analysis/refresh-pilot/refresh_summary.json unchanged", runs=runs,
             decisions_outside_domain=dict(outside), non_stationary_source=True)
    (out / "pilot_sensitivity.json").write_text(json.dumps(o, indent=1))
    return o


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--parts", default="e06b,replay,pilot")
    ap.add_argument("--instances", type=int, default=30000)
    a = ap.parse_args()
    frozen = json.load(open(a.models))["frozen"]
    sh = SHat(frozen)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    os.chdir(ROOT)
    for part in a.parts.split(","):
        o = {"e06b": lambda: part_e06b(sh, a.instances, out), "replay": lambda: part_replay(sh, out),
             "pilot": lambda: part_pilot(sh, out)}[part]()
        print(part, "done")


if __name__ == "__main__":
    main()
