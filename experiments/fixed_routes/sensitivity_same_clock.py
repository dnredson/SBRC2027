"""Sensitivity analysis (separate from the frozen analysis): clock domain of the service-vs-reference CPU match.

The frozen `experiments/fixed_routes/analyze.py` matched each request's `t_exec_start` (wall clock OF THE NODE)
to the truth stream after correcting the truth timestamps by the D4 offset (i.e. moved into the CONTROLLER's
domain), so the two sides of the comparison were in different clock domains (issue raised by Aira).  Both
`t_exec_start` and `truth.ts` are written by the node itself, so the correct match uses both RAW (same domain).

This script recomputes only that match, both ways, and reports how many requests get a different truth sample
and how the per-bin / per-regime service summaries change.  The frozen summary is NOT modified.

Usage: sensitivity_same_clock.py <fixed-routes campaign dir> --clock <clock_monitor.jsonl> --out <json>
"""
import argparse
import bisect
import collections
import glob
import json
import os
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "refresh_pilot"))
from analyze import Clock, load_clock  # noqa: E402  (same D4 implementation as the frozen analysis)


def jl(p):
    with open(p) as f:
        return [json.loads(l) for l in f if l.strip()]


def summ(v):
    return dict(n=len(v), mean=statistics.mean(v), median=statistics.median(v)) if v else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("campaign")
    ap.add_argument("--clock", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    clock = Clock(load_clock(a.clock))
    runs = []
    tot = collections.Counter()
    for rj in sorted(glob.glob(os.path.join(a.campaign, "*", "run.json"))):
        d = os.path.dirname(rj)
        run = json.load(open(rj))["run"]
        if run.get("policy") != "fixed":
            continue
        node = run["fixed_node"]
        tp = os.path.join(d, "truth", "truth-%s.jsonl" % node)
        if not os.path.exists(tp):
            continue
        rows = sorted(jl(tp), key=lambda r: r["ts"])
        raw = [r["ts"] for r in rows]
        adj = []
        for r in rows:
            o = clock.offset(node, r["ts"])
            adj.append(r["ts"] - (o if o is not None else 0.0))
        cpu = [r["cpu"] for r in rows]
        bins = {"frozen_mixed": collections.defaultdict(list), "same_domain": collections.defaultdict(list)}
        changed = n = 0
        bin_changed = 0
        for x in jl(os.path.join(d, "decisions.jsonl")):
            if not (x.get("ok") and x.get("t_exec_start") and x.get("exec_mono_ms") is not None):
                continue
            i_m = bisect.bisect_right(adj, x["t_exec_start"]) - 1
            i_s = bisect.bisect_right(raw, x["t_exec_start"]) - 1
            if i_m < 0 or i_s < 0:
                continue
            n += 1
            changed += int(i_m != i_s)
            bm, bs = int(cpu[i_m] // 10) * 10, int(cpu[i_s] // 10) * 10
            bin_changed += int(bm != bs)
            bins["frozen_mixed"][bm].append(x["exec_mono_ms"])
            bins["same_domain"][bs].append(x["exec_mono_ms"])
        tot["requests"] += n
        tot["sample_changed"] += changed
        tot["bin_changed"] += bin_changed
        runs.append(dict(run_id=run["run_id"], block=run["block"], node=node, n=n, truth_sample_changed=changed,
                         cpu_bin_changed=bin_changed,
                         bins={k: {str(b): summ(v) for b, v in sorted(bb.items())} for k, bb in bins.items()}))
    out = dict(note="sensitivity only; frozen analysis/fixed-routes/fixed_routes_summary.json is unchanged",
               totals=dict(tot), share_sample_changed=tot["sample_changed"] / tot["requests"] if tot["requests"] else None,
               share_bin_changed=tot["bin_changed"] / tot["requests"] if tot["requests"] else None, runs=runs)
    with open(a.out, "w") as f:
        json.dump(out, f, indent=1, sort_keys=True)
    print(json.dumps({k: out[k] for k in ("totals", "share_sample_changed", "share_bin_changed")}))
    for r in runs:
        if r["node"] == "mist-ros":
            fm, sd = r["bins"]["frozen_mixed"], r["bins"]["same_domain"]
            print(r["block"], r["node"], "changed", r["truth_sample_changed"], "/", r["n"],
                  {b: (fm.get(b) or {}).get("n") for b in sorted(set(fm) | set(sd))},
                  {b: (sd.get(b) or {}).get("n") for b in sorted(set(fm) | set(sd))})


if __name__ == "__main__":
    main()
