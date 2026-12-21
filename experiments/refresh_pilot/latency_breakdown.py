#!/usr/bin/env python3
"""Refresh pilot, post-hoc (NOT pre-registered) descriptive breakdown, written after seeing the results.

1. Per run: realised client e2e latency by destination, destination shares, and the "Pi-always" counterfactual
   gap = run mean e2e - mean e2e of the requests the run itself sent to mist-ros (assumes the Pi's service
   time does not change if it receives the extra ~1 req/s; supported by part 2 and by its ~2 % utilisation).
2. Service-model check: worker execution time vs the TRUE CPU of the node at the decision instant (truth stream,
   latest sample at or before t_decision_start), in 10-point bins, compared with the decision-rule factor c(u)
   applied to the low-load execution time (the factor the policy and the modelled regret assume).

Usage: latency_breakdown.py <campaign_dir> --out <file.json>
"""
import argparse
import bisect
import collections
import glob
import json
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
from freshbind.decision_rule import cost as c_v2  # noqa: E402


def jl(p):
    with open(p) as f:
        return [json.loads(x) for x in f if x.strip()]


def mean(xs):
    return sum(xs) / len(xs) if xs else None


def pct(xs, q):
    xs = sorted(xs)
    if not xs:
        return None
    k = (len(xs) - 1) * q
    lo = int(k)
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("campaign")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    runs, pts = [], collections.defaultdict(list)
    for rj in sorted(glob.glob(os.path.join(a.campaign, "*", "run.json"))):
        d = os.path.dirname(rj)
        run = json.load(open(rj))["run"]
        reqs = {r["req_id"]: r for r in jl(os.path.join(d, "requests.jsonl"))}
        decs = jl(os.path.join(d, "decisions.jsonl"))
        truth = {}
        for p in glob.glob(os.path.join(d, "truth", "truth-*.jsonl")):
            rows = sorted(jl(p), key=lambda r: r["ts"])
            if rows:
                truth[rows[0]["node"]] = ([r["ts"] for r in rows], [r["cpu"] for r in rows])
        by = collections.defaultdict(list)
        for x in decs:
            q = reqs.get(x["req_id"])
            if q and q.get("ok"):
                by[x["node"]].append((q["t_reply"] - q["t_gen"]) * 1000)
            if x.get("t_exec_end") and x.get("t_exec_start") and x["node"] in truth:
                ts, cpu = truth[x["node"]]
                i = bisect.bisect_right(ts, x["t_decision_start"]) - 1
                if i >= 0:
                    pts[x["node"]].append((cpu[i], (x["t_exec_end"] - x["t_exec_start"]) * 1000))
        allv = [v for vs in by.values() for v in vs]
        mist = by.get("mist-ros", [])
        runs.append(dict(run_id=run["run_id"], block=run["block"], refresh=run.get("refresh"),
                         e2e_mean=mean(allv), e2e_p95=pct(allv, .95),
                         by_destination={k: dict(n=len(v), e2e_mean=mean(v), e2e_p95=pct(v, .95)) for k, v in by.items()},
                         share_mist=len(mist) / len(allv) if allv else None,
                         pi_always_gap_ms=(mean(allv) - mean(mist)) if mist else None))
    model = {}
    for n, v in pts.items():
        base = [e for u, e in v if u < 50]
        e0 = pct(base, .5) if base else None
        u0 = mean([u for u, e in v if u < 50]) if base else None
        bins = collections.defaultdict(list)
        for u, e in v:
            bins[min(int(u // 10) * 10, 90)].append((u, e))
        model[n] = dict(low_load_exec_p50_ms=e0, low_load_mean_cpu=u0, bins={
            str(b): dict(n=len(x), mean_cpu=mean([u for u, _ in x]), exec_mean_ms=mean([e for _, e in x]),
                         exec_p95_ms=pct([e for _, e in x], .95),
                         model_exec_ms=(e0 * c_v2(mean([u for u, _ in x])) / c_v2(u0)) if e0 else None)
            for b, x in sorted(bins.items())})
    json.dump(dict(runs=runs, service_model_check=model), open(a.out, "w"), indent=1)
    print("%-8s %-17s %7s %7s %6s %8s" % ("block", "refresh", "e2e", "e2e95", "mist%", "gap_Pi"))
    for r in sorted(runs, key=lambda r: (r["block"], r["refresh"])):
        print("%-8s %-17s %7.1f %7.1f %6.1f %8.1f" % (r["block"], r["refresh"], r["e2e_mean"], r["e2e_p95"],
                                                     100 * r["share_mist"], r["pi_always_gap_ms"]))
    for n, m in model.items():
        print(n, "low-load exec p50 %.1f ms" % m["low_load_exec_p50_ms"])
        for b, x in m["bins"].items():
            print("   cpu~%5.1f%%  n=%4d  exec %.1f (p95 %.1f)  model %.1f" % (
                x["mean_cpu"], x["n"], x["exec_mean_ms"], x["exec_p95_ms"], x["model_exec_ms"]))


if __name__ == "__main__":
    main()
