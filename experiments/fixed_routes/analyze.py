#!/usr/bin/env python3
"""Fixed-route diagnostic: registered analysis (experiments/fixed_routes/PROTOCOL.md), written BEFORE collection.

Unit of replication = seed block (4 blocks).  Requests are repeated measures inside a run and are never treated as
independent replicates: every between-arm summary is computed per block first; across blocks only the 4 block values,
their equal-weight mean and their min/max are reported (no p-values, no CIs from requests).

Per run (measured window = the 299 scheduled requests):
  e2e (client, wall and monotonic), p50/p95, failures, deadline violations (a failure counts as a violation; latency
  means are over successes and the denominator is reported), destination shares, shadow (LV-v2) choice shares,
  controller decision time (monotonic), worker execution (monotonic), dispatch time.
  Programmed regime of each request: the registered load trace of each edge at the scheduled instant
  (t0 + warmup + offset_s), "high" iff value >= the profile level.
  Service vs reference CPU (truth stream, D4-corrected, latest sample at or before t_exec_start) and the v2 model
  service points*us_per_point*c_v2(cpu)/1000 for the same requests.
Per block:
  primary contrast  C = mean e2e(last_value_v2) - mean e2e(fixed_pi)   (successes; failures reported beside it)
  the same contrast within each programmed Pi regime (low/high), and every arm minus fixed_pi;
  request-matched cross-run comparison: for each req_id the three fixed-route latencies of the block (same scheduled
  load and request, different runs) -> best fixed route per request and LV's gap to it (descriptive; between-run
  noise is not separable with one run per arm).
Validity checks (interrupt/flag, never silently drop):
  ids_reconciled, destination_correct (fixed arms: 100 % to target; LV: any), same_load_and_plan_in_block
  (loadgen/reqgen commands identical across the 4 arms and the emitted traces equal the registered hashes),
  no_run_overlap, clock_coverage (every request has a D4 offset estimate within 30 s), no decision probes.

Usage: analyze.py <campaign_dir> --clock <clock_monitor.jsonl> --registered analysis/fixed-routes/registered
       [--out file.json]
"""
import argparse
import bisect
import collections
import glob
import hashlib
import json
import math
import os
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "experiments", "refresh_pilot"))
from freshbind.decision_rule import cost as c_v2  # noqa: E402
from analyze import Clock, load_clock  # noqa: E402  (refresh pilot D4 implementation, reused unchanged)

EDGES = ("mist-ros", "fog-jetson")
ARMS = ("last_value_v2", "fixed_pi", "fixed_jetson", "fixed_cloud")
TARGET = {"fixed_pi": "mist-ros", "fixed_jetson": "fog-jetson", "fixed_cloud": "cloud-luffyub"}


def jl(p):
    if not os.path.exists(p):
        return []
    with open(p) as f:
        return [json.loads(x) for x in f if x.strip()]


def pct(xs, q):
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    k = (len(xs) - 1) * q
    lo, hi = int(math.floor(k)), int(math.ceil(k))
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


def mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def summ(xs):
    xs = [x for x in xs if x is not None]
    return dict(n=len(xs), mean=mean(xs), p50=pct(xs, .5), p95=pct(xs, .95), max=pct(xs, 1.0))


def emitted_hash(cmd):
    """Re-emit the trace of a planned loadgen command (--emit-trace) and hash it like register_traces.py."""
    i = cmd.index("freshbind/testbed/loadgen.py")
    args = [a for a in cmd[i + 1:]]
    if "--start-at" in args:
        j = args.index("--start-at")
        del args[j:j + 2]
    out = subprocess.check_output([sys.executable, os.path.join(ROOT, "freshbind/testbed/loadgen.py")] + args +
                                  ["--emit-trace"], universal_newlines=True)
    return hashlib.sha256(json.dumps(json.loads(out)).encode()).hexdigest(), json.loads(out)


def analyze_run(d, clock, registered, regdir):
    rj = json.load(open(os.path.join(d, "run.json")))
    run = rj["run"]
    plan = json.load(open(os.path.join(d, "plan.json")))
    nodes = {n["name"]: n for n in json.load(open(os.path.join(d, "nodes.json")))}
    reqs = jl(os.path.join(d, "requests.jsonl"))
    decs = {x["req_id"]: x for x in jl(os.path.join(d, "decisions.jsonl"))}
    t0, warm = plan["t0"], run["warmup_s"]
    # programmed regimes from the planned load commands (and check them against the registered hashes)
    loads, hashes = {}, {}
    for name, cmd in plan["plan"]:
        if name.startswith("loadgen-"):
            h, obj = emitted_hash(cmd)
            node = name[len("loadgen-"):]
            loads[node] = obj
            hashes[node] = h
    seed_dir = "seed-%d" % run["exo_seed"]
    expected_ids = set(x["req_id"] for x in json.load(open(os.path.join(regdir, seed_dir, "arrivals.json"))))
    reg_ok = all(registered.get("%s/load-%s.json" % (seed_dir, n)) == h for n, h in hashes.items())
    truth = {}
    for p in glob.glob(os.path.join(d, "truth", "truth-*.jsonl")):
        rows = sorted(jl(p), key=lambda r: r["ts"])
        if rows:
            n = rows[0]["node"]
            adj = []
            for r in rows:
                o = clock.offset(n, r["ts"])
                adj.append(r["ts"] - (o if o is not None else 0.0))
            truth[n] = (adj, [r["cpu"] for r in rows])
    per = {}
    uncovered = 0
    for q in reqs:
        x = decs.get(q["req_id"])
        sched = t0 + warm + q["offset_s"]
        regime = {}
        for n in EDGES:
            if n in loads:
                k = int(sched - t0)
                tr = loads[n]["trace"]
                regime[n] = "high" if 0 <= k < len(tr) and tr[k] >= float(loads[n]["intensity"]) else "low"
        rec = dict(ok=bool(q.get("ok")), e2e=(q["t_reply"] - q["t_gen"]) * 1000 if q.get("ok") else None,
                   e2e_mono=q.get("e2e_mono_ms") if q.get("ok") else None,
                   deadline_ms=q.get("deadline_ms"), node=x["node"] if x else None,
                   shadow=x.get("shadow_node") if x else None, regime=regime,
                   decision_ms=x.get("decision_compute_mono_ms") if x else None,
                   exec_ms=x.get("exec_mono_ms") if x else None, dispatch_ms=x.get("dispatch_mono_ms") if x else None,
                   probed=bool(x and (x.get("refresh") or {}).get("asked")))
        if x and x.get("t_exec_start") and x["node"] in truth:
            ts, cpu = truth[x["node"]]
            i = bisect.bisect_right(ts, x["t_exec_start"]) - 1
            if i >= 0:
                v = nodes[x["node"]]
                rec["ref_cpu"] = cpu[i]
                rec["model_service_ms"] = q["params"]["points"] * v["us_per_point"] / 1000.0 * c_v2(cpu[i])
        if x:
            for n in EDGES:
                if clock.available() and clock.offset(n, x["t_decision_start"]) is None:
                    uncovered += 1
        rec["violation"] = (not rec["ok"]) or (rec["deadline_ms"] is not None and rec["e2e"] > rec["deadline_ms"])
        per[q["req_id"]] = rec
    vals = list(per.values())
    succ = [r for r in vals if r["ok"]]
    out = dict(run_id=run["run_id"], block=run["block"], arm=run["arm"], seed=run["exo_seed"],
               order_index=rj.get("order_index"), t0=t0, t_window=(t0 + warm, t0 + warm + run["duration_s"]),
               requests=len(reqs), decisions=len(decs), successes=len(succ), failures=len(vals) - len(succ),
               deadline_violations=sum(r["violation"] for r in vals),
               e2e_ms=summ([r["e2e"] for r in succ]), e2e_mono_ms=summ([r["e2e_mono"] for r in succ]),
               destinations=dict(collections.Counter(r["node"] for r in vals)),
               shadow=dict(collections.Counter(r["shadow"] for r in vals)),
               decision_mono_ms=summ([r["decision_ms"] for r in vals]),
               dispatch_mono_ms=summ([r["dispatch_ms"] for r in succ]),
               by_pi_regime={g: dict(n=len(rs), e2e_ms=summ([r["e2e"] for r in rs if r["ok"]]),
                                     failures=sum(not r["ok"] for r in rs),
                                     destinations=dict(collections.Counter(r["node"] for r in rs)))
                             for g, rs in group(vals, lambda r: r["regime"].get("mist-ros")).items()},
               service_vs_reference={}, load_hashes=hashes, load_matches_registered=reg_ok,
               ids_reconciled=(len(reqs) == len(decs) == len(expected_ids) and set(per) == set(decs) == expected_ids),
               probes=sum(r["probed"] for r in vals), clock_uncovered=uncovered,
               reqgen_cmd=[c for c in plan["reqgen"] if not c.endswith("requests.jsonl")])
    tgt = TARGET.get(run["arm"])
    out["destination_correct"] = (tgt is None) or out["destinations"] == {tgt: len(vals)}
    for n in nodes:
        rs = [r for r in succ if r["node"] == n and r.get("ref_cpu") is not None]
        if not rs:
            continue
        bins = group(rs, lambda r: min(int(r["ref_cpu"] // 10) * 10, 90))
        out["service_vs_reference"][n] = {str(b): dict(n=len(x), ref_cpu=mean([r["ref_cpu"] for r in x]),
                                                       exec_ms=summ([r["exec_ms"] for r in x]),
                                                       model_service_ms=mean([r["model_service_ms"] for r in x]))
                                          for b, x in sorted(bins.items())}
        out["service_vs_reference"][n]["by_programmed_regime"] = {
            g: dict(n=len(x), exec_ms=summ([r["exec_ms"] for r in x]), ref_cpu=mean([r["ref_cpu"] for r in x]))
            for g, x in group(rs, lambda r: r["regime"].get(n, "n/a")).items()}
    return out, per


def group(xs, key):
    g = collections.defaultdict(list)
    for x in xs:
        g[key(x)].append(x)
    return dict(g)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("campaign")
    ap.add_argument("--clock", required=True)
    ap.add_argument("--registered", required=True)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    registered = {}
    for line in open(os.path.join(a.registered, "SHA256SUMS")):
        if line.strip():
            h, p = line.split()
            registered[p] = h
    clock = Clock(load_clock(a.clock))
    runs, per = [], {}
    for rj in sorted(glob.glob(os.path.join(a.campaign, "*", "run.json"))):
        r, p = analyze_run(os.path.dirname(rj), clock, registered, a.registered)
        runs.append(r)
        per[(r["block"], r["arm"])] = p
    blocks = collections.defaultdict(dict)
    for r in runs:
        blocks[r["block"]][r["arm"]] = r
    checks, contrasts = [], {}
    for r in runs:
        for k in ("ids_reconciled", "destination_correct", "load_matches_registered"):
            checks.append(dict(run=r["run_id"], arm=r["arm"], block=r["block"], check=k, ok=bool(r[k])))
        checks.append(dict(run=r["run_id"], check="no_decision_probes", ok=r["probes"] == 0))
        checks.append(dict(run=r["run_id"], check="clock_coverage", ok=r["clock_uncovered"] == 0))
    wins = sorted((r["t_window"][0], r["t_window"][1], r["run_id"]) for r in runs)
    checks.append(dict(check="no_run_overlap", ok=all(wins[i][1] <= wins[i + 1][0] for i in range(len(wins) - 1))))
    for b, arms in sorted(blocks.items()):
        same = len({json.dumps(x["load_hashes"], sort_keys=True) for x in arms.values()}) == 1 and \
            len({json.dumps(x["reqgen_cmd"][:-2]) for x in arms.values()}) == 1
        checks.append(dict(block=b, check="same_load_and_plan_in_block", ok=same and len(arms) == 4))
        if not all(k in arms for k in ARMS):
            continue
        m = {k: arms[k]["e2e_ms"]["mean"] for k in ARMS}
        c = dict(lv_minus_fixed_pi=m["last_value_v2"] - m["fixed_pi"],
                 arm_minus_fixed_pi={k: m[k] - m["fixed_pi"] for k in ARMS},
                 failures={k: arms[k]["failures"] for k in ARMS},
                 deadline_violations={k: arms[k]["deadline_violations"] for k in ARMS})
        c["by_pi_regime"] = {}
        for g in ("low", "high"):
            gm = {k: ((arms[k]["by_pi_regime"].get(g) or {}).get("e2e_ms") or {}).get("mean") for k in ARMS}
            c["by_pi_regime"][g] = dict(n=(arms["fixed_pi"]["by_pi_regime"].get(g) or {}).get("n"),
                                        arm_minus_fixed_pi={k: (gm[k] - gm["fixed_pi"]) if None not in
                                                            (gm[k], gm["fixed_pi"]) else None for k in ARMS})
        # request-matched cross-run comparison (descriptive)
        fx = {k: per[(b, k)] for k in ("fixed_pi", "fixed_jetson", "fixed_cloud")}
        lv = per[(b, "last_value_v2")]
        best, gap, lv_best, shadow_gap = collections.Counter(), [], 0, []
        for rid, rl in lv.items():
            lat = {TARGET[k]: fx[k][rid]["e2e"] for k in fx if rid in fx[k] and fx[k][rid]["ok"]}
            if len(lat) < 3 or not rl["ok"]:
                continue
            bn = min(lat, key=lat.get)
            best[bn] += 1
            gap.append(rl["e2e"] - lat[bn])
            lv_best += rl["node"] == bn
            shadow_gap.append(lat[rl["node"]] - lat[bn])     # LV's chosen destination, latency of its fixed run
        c["request_matched"] = dict(n=len(gap), best_fixed_route=dict(best), lv_minus_best_fixed_ms=mean(gap),
                                    lv_chose_best_share=lv_best / float(len(gap)) if gap else None,
                                    lv_choice_evaluated_in_fixed_runs_minus_best_ms=mean(shadow_gap))
        contrasts[b] = c
    agg = {}
    if contrasts:
        vals = [c["lv_minus_fixed_pi"] for c in contrasts.values()]
        agg = dict(blocks=len(vals), lv_minus_fixed_pi_equal_weight_mean=mean(vals), min=min(vals), max=max(vals),
                   sign_count_positive=sum(v > 0 for v in vals))
        for g in ("low", "high"):
            vs = [c["by_pi_regime"][g]["arm_minus_fixed_pi"]["last_value_v2"] for c in contrasts.values()
                  if c["by_pi_regime"][g]["arm_minus_fixed_pi"]["last_value_v2"] is not None]
            agg["lv_minus_fixed_pi_regime_" + g] = dict(mean=mean(vs), min=min(vs) if vs else None,
                                                         max=max(vs) if vs else None)
    res = dict(runs=runs, checks=checks, all_checks_ok=all(c["ok"] for c in checks), contrasts=contrasts,
               across_blocks=agg)
    out = a.out or os.path.join(a.campaign, "fixed_routes_summary.json")
    with open(out, "w") as f:
        json.dump(res, f, indent=1, sort_keys=True)
    print("%-7s %-14s %4s %4s %4s %7s %7s  %s" % ("block", "arm", "ok", "fail", "viol", "e2e", "e2e95", "destinations"))
    for r in sorted(runs, key=lambda r: (r["block"], ARMS.index(r["arm"]))):
        print("%-7s %-14s %4d %4d %4d %7.1f %7.1f  %s" % (r["block"], r["arm"], r["successes"], r["failures"],
                                                         r["deadline_violations"], r["e2e_ms"]["mean"] or float("nan"),
                                                         r["e2e_ms"]["p95"] or float("nan"), r["destinations"]))
    for b, c in sorted(contrasts.items()):
        print(b, "LV - fixed_pi = %.2f ms" % c["lv_minus_fixed_pi"], "by Pi regime:",
              {g: (round(v["arm_minus_fixed_pi"]["last_value_v2"], 2)
                   if v["arm_minus_fixed_pi"]["last_value_v2"] is not None else None) for g, v in c["by_pi_regime"].items()})
    print("across blocks:", json.dumps(agg))
    bad = [c for c in checks if not c["ok"]]
    print("checks:", "ALL OK" if not bad else bad)


if __name__ == "__main__":
    main()
