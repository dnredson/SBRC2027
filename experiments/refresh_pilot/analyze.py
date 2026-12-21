#!/usr/bin/env python3
"""Refresh pilot: per-run operational metrics and acceptance checks (exploratory; no inference).

Usage: analyze.py <campaign_out_dir> [--out DIR]

Per run (measured window = the request-generator window):
  latency     e2e = reqgen t_reply - t_gen (client view), controller t_complete - t_arrival; mean/p50/p95
  deadlines   miss = not ok, or e2e > deadline_ms; failures and requests without reply kept as results
  probes      requests that probed, per-node RTT, waiting time before the decision, timeouts, repeated samples
  bytes       telemetry payload / IPv4+UDP wire bytes per second; probe request+reply bytes (both directions)
  age         information age at the decision (chosen node, oldest edge), by source (push/probe_own/probe_cached)
  reuse       uses per stored probe observation (observations.jsonl), share of decisions on cached probe values
  inflight    controller in-flight dispatches at decision
  service     worker execution time per node, destination mix
  regret      modelled cost (decision-rule v2, node calibration) with the TRUE CPU at the decision instant
              (truth stream, 4 Hz, latest sample at or before t_decision_start): chosen minus best, ms
Acceptance checks (REFRESH_PILOT_PROPOSAL.md): same probe calendar in the two P4 arms of a block; no
future sample used; no regression of the observation store; requests = decisions = replies reconciled;
byte accounting present.

Clock correction (deviation D4 of PILOT_PROTOCOL.md, registered before collection): ages and truth timestamps
mix node clocks (sample_ts, truth ts) with the controller clock.  When a clock-monitor log is available
(clock_monitor.py; default <campaign>/clock_monitor.jsonl), the per-burst minimum-rtt offset (node minus
controller) is interpolated at each instant and removed: age_corr = age + offset, truth_ts_ctrl = ts - offset.
Corrected metrics carry the suffix _clockcorr; the causality acceptance check uses the corrected ages
(no_future_values_clockcorr) and the raw check is kept as information.  Nodes without monitor samples (the
cloud runs on the controller host) have offset 0.
"""
import argparse
import bisect
import collections
import glob
import json
import math
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
from freshbind.decision_rule import cost as c_v2  # noqa: E402


def jl(path):
    if not os.path.exists(path):
        return []
    out = []
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass
    return out


def pct(xs, q):
    xs = sorted(x for x in xs if x is not None and not (isinstance(x, float) and math.isnan(x)))
    if not xs:
        return None
    k = (len(xs) - 1) * q
    lo, hi = int(math.floor(k)), int(math.ceil(k))
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


def mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def summ(xs):
    return dict(n=len([x for x in xs if x is not None]), mean=mean(xs), p50=pct(xs, .5), p95=pct(xs, .95),
                max=pct(xs, 1.0))


def load_clock(path):
    """{node: (sorted burst times, offset seconds of the min-rtt probe of each burst)}"""
    bursts = collections.defaultdict(list)
    for r in jl(path):
        if r.get("ok"):
            bursts[(r["node"], r["burst_t"])].append(r)
    series = collections.defaultdict(list)
    for (node, bt), rs in bursts.items():
        best = min(rs, key=lambda r: r["rtt_ms"])
        series[node].append((bt, best["offset_ms"] / 1000.0, best["rtt_ms"]))
    return {n: sorted(v) for n, v in series.items()}


class Clock(object):
    MAX_GAP_S = 30.0

    def __init__(self, series):
        self.s = series or {}
        self.t = {n: [x[0] for x in v] for n, v in self.s.items()}

    def available(self):
        return bool(self.s)

    def offset(self, node, t):
        """node-minus-controller offset (s) at controller time t; 0 for nodes never monitored; None if no
        estimate within MAX_GAP_S."""
        if node not in self.s:
            return 0.0
        ts, v = self.t[node], self.s[node]
        i = bisect.bisect_right(ts, t)
        if i == 0:
            return v[0][1] if ts[0] - t <= self.MAX_GAP_S else None
        if i == len(ts):
            return v[-1][1] if t - ts[-1] <= self.MAX_GAP_S else None
        t0, o0 = v[i - 1][0], v[i - 1][1]
        t1, o1 = v[i][0], v[i][1]
        if min(t - t0, t1 - t) > self.MAX_GAP_S:
            return None
        return o0 + (o1 - o0) * (t - t0) / (t1 - t0)

    def window_summary(self, w0, w1):
        out = {}
        for n, v in self.s.items():
            xs = [o * 1000 for t, o, _ in v if w0 is not None and w0 - 10 <= t <= w1 + 10]
            rt = [r for t, _, r in v if w0 is not None and w0 - 10 <= t <= w1 + 10]
            out[n] = dict(offset_ms=summ(xs), offset_min_ms=min(xs) if xs else None,
                          offset_max_ms=max(xs) if xs else None, burst_min_rtt_ms=summ(rt))
        return out


def analyze_run(d, clock=None):
    clock = clock or Clock({})
    run = json.load(open(os.path.join(d, "run.json")))["run"]
    nodes = {n["name"]: n for n in json.load(open(os.path.join(d, "nodes.json")))}
    reqs = jl(os.path.join(d, "requests.jsonl"))
    decs = jl(os.path.join(d, "decisions.jsonl"))
    tel = jl(os.path.join(d, "telemetry.jsonl"))
    obs = jl(os.path.join(d, "observations.jsonl"))
    plan = json.load(open(os.path.join(d, "plan.json")))
    truth = {}
    for p in glob.glob(os.path.join(d, "truth", "truth-*.jsonl")):
        rows = sorted(jl(p), key=lambda r: r["ts"])
        if rows:
            truth[rows[0]["node"]] = ([r["ts"] for r in rows], [r["cpu"] for r in rows])
    out = dict(run_id=run["run_id"], block=run["block"], refresh=run.get("refresh"), T_s=run["interval_s"],
               probe_delay_ms=run.get("probe_delay_ms"), policy=run["policy"])
    # window = reqgen window
    if reqs:
        w0, w1 = min(r["t_gen"] for r in reqs), max(r.get("t_reply", r["t_gen"]) for r in reqs)
    else:
        w0 = w1 = None
    dur = (w1 - w0) if reqs else None
    # ---------------- reconciliation & latency
    by_id = {r["req_id"]: r for r in decs}
    e2e = [(r["t_reply"] - r["t_gen"]) * 1000 for r in reqs if r.get("ok")]
    ctl = [(r["t_complete"] - r["t_arrival"]) * 1000 for r in decs if r.get("ok")]
    miss = 0
    for r in reqs:
        dl = r.get("deadline_ms")
        if not r.get("ok") or (dl is not None and (r["t_reply"] - r["t_gen"]) * 1000 > dl):
            miss += 1
    out.update(requests=len(reqs), decisions=len(decs), replies_ok=sum(1 for r in reqs if r.get("ok")),
               failures=sum(1 for r in reqs if not r.get("ok")),
               requests_without_decision=sum(1 for r in reqs if r["req_id"] not in by_id),
               deadline_misses=miss, deadline_miss_rate=miss / len(reqs) if reqs else None,
               e2e_ms=summ(e2e), controller_ms=summ(ctl))
    # ---------------- probes
    ref = [r.get("refresh") or {} for r in decs]
    probing = [x for x in ref if x.get("asked")]
    rtts = collections.defaultdict(list)
    timeouts = repeated = replies = 0
    probe_up = probe_down = probe_wire_up = probe_wire_down = 0
    for x in probing:
        for name, p in (x.get("probes") or {}).items():
            probe_up += p.get("bytes_up", 0)
            probe_wire_up += p.get("wire_up", 0)
            if p.get("ok"):
                replies += 1
                rtts[name].append(p["rtt_ms"])
                probe_down += p.get("bytes_down", 0)
                probe_wire_down += p.get("wire_down", 0)
                repeated += bool(p.get("repeated"))
            else:
                timeouts += 1
    out.update(probing_requests=len(probing), probe_replies=replies, probe_timeouts=timeouts,
               probe_repeated_samples=repeated,
               probe_rtt_ms={k: summ(v) for k, v in rtts.items()},
               probe_wait_ms_probing=summ([x.get("probe_wait_ms") for x in probing]))
    # ---------------- bytes
    tw = [m for m in tel if w0 is None or w0 <= m.get("recv_ts", 0) <= w1]
    out["bytes_per_s"] = dict(
        telemetry_payload=sum(m.get("_payload_bytes", 0) for m in tw) / dur if dur else None,
        telemetry_wire_ipv4_udp=sum(m.get("_wire_bytes_ipv4_udp", 0) for m in tw) / dur if dur else None,
        telemetry_msgs=len(tw) / dur if dur else None,
        probe_payload_up=probe_up / dur if dur else None, probe_payload_down=probe_down / dur if dur else None,
        probe_wire_both=(probe_wire_up + probe_wire_down) / dur if dur else None,
        probe_msgs=(sum(len(x.get("probes") or {}) for x in probing) + replies) / dur if dur else None)
    b = out["bytes_per_s"]
    if dur:
        b["total_wire"] = b["telemetry_wire_ipv4_udp"] + b["probe_wire_both"]
        b["total_msgs"] = b["telemetry_msgs"] + b["probe_msgs"]
    # ---------------- age / sources / inflight / regret / destinations
    src = collections.Counter()
    age_chosen, age_oldest_edge, inflight, regret, future = [], [], [], [], 0
    age_chosen_c, age_oldest_edge_c, regret_c, future_c, uncorrectable = [], [], [], 0, 0
    tc = {}
    if clock.available():
        for n in truth:
            ts, cpu = truth[n]
            adj = []
            for t in ts:
                o = clock.offset(n, t)
                adj.append(t - (o if o is not None else 0.0))
            tc[n] = (adj, cpu)
    dest = collections.Counter()
    edges = [n for n, v in nodes.items() if v.get("probe")]
    for r in decs:
        x = r.get("refresh") or {}
        used = x.get("used") or {}
        dest[r["node"]] += 1
        if r["node"] in used:
            src[used[r["node"]]["source"]] += 1
            age_chosen.append(used[r["node"]]["age_s"])
        ea = [used[e]["age_s"] for e in edges if e in used and used[e]["age_s"] is not None]
        if ea:
            age_oldest_edge.append(max(ea))
        future += sum(1 for u in used.values() if u.get("age_s") is not None and u["age_s"] < -0.002)
        if clock.available():
            tdec = r["t_decision_start"]
            corr = {}
            for k, u in used.items():
                if u.get("age_s") is None:
                    continue
                o = clock.offset(k, tdec)
                if o is None:
                    uncorrectable += 1
                    continue
                corr[k] = u["age_s"] + o
            if r["node"] in corr:
                age_chosen_c.append(corr[r["node"]])
            eac = [corr[e] for e in edges if e in corr]
            if eac:
                age_oldest_edge_c.append(max(eac))
            future_c += sum(1 for v in corr.values() if v < -0.002)
        snap = r.get("snapshot") or {}
        inflight.append(sum(v.get("inflight", 0) for v in snap.values() if isinstance(v, dict)))
        pts = 1300 if r.get("demand") == "low" else None
        if truth and pts and all(n in truth for n in nodes):
            costs = {}
            for n, v in nodes.items():
                ts, cpu = truth[n]
                i = bisect.bisect_right(ts, r["t_decision_start"]) - 1
                if i < 0:
                    break
                costs[n] = v["rtt_ms"] + pts * v["us_per_point"] / 1000.0 * c_v2(cpu[i])
            if len(costs) == len(nodes):
                regret.append(costs[r["node"]] - min(costs.values()))
        if tc and pts and all(n in tc for n in nodes):
            costs = {}
            for n, v in nodes.items():
                ts, cpu = tc[n]
                i = bisect.bisect_right(ts, r["t_decision_start"]) - 1
                if i < 0:
                    break
                costs[n] = v["rtt_ms"] + pts * v["us_per_point"] / 1000.0 * c_v2(cpu[i])
            if len(costs) == len(nodes):
                regret_c.append(costs[r["node"]] - min(costs.values()))
    out.update(decision_value_source=dict(src), age_chosen_s=summ(age_chosen), age_oldest_edge_s=summ(age_oldest_edge),
               inflight_at_decision=summ(inflight), destinations=dict(dest),
               modelled_regret_true_cpu_ms=summ(regret), used_values_from_future=future)
    if clock.available():
        out.update(clock_correction=True, clock_offsets=clock.window_summary(w0, w1),
                   age_chosen_s_clockcorr=summ(age_chosen_c), age_oldest_edge_s_clockcorr=summ(age_oldest_edge_c),
                   modelled_regret_true_cpu_ms_clockcorr=summ(regret_c),
                   used_values_from_future_clockcorr=future_c, ages_without_clock_estimate=uncorrectable)
    else:
        out["clock_correction"] = False
    # ---------------- reuse
    probe_obs = [o for o in obs if o.get("source") == "probe"]
    out["reuse"] = dict(probe_observations_replaced=len(probe_obs), uses_per_probe_obs=summ([o["uses"] for o in probe_obs]),
                        reuses_after_own_request=sum(max(0, o["uses"] - 1) for o in probe_obs),
                        decisions_on_cached_probe=src.get("probe_cached", 0))
    regress = 0
    last = {}
    for o in obs:                       # replaced events are in store order; sample_ts must be non-decreasing
        k = o["node"]
        if k in last and o["sample_ts"] < last[k] - 1e-9:
            regress += 1
        last[k] = o["sample_ts"]
    out["store_regressions"] = regress
    # ---------------- service
    svc = collections.defaultdict(list)
    for r in decs:
        if r.get("t_exec_end") and r.get("t_exec_start"):
            svc[r["node"]].append((r["t_exec_end"] - r["t_exec_start"]) * 1000)
    out["service_exec_ms"] = {k: summ(v) for k, v in svc.items()}
    out["probe_calendar"] = [x.get("arrival_index") for x in ref if x.get("asked")]
    out["t0"] = plan.get("t0")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("campaign")
    ap.add_argument("--out", default=None)
    ap.add_argument("--clock", default=None, help="clock_monitor.jsonl (default <campaign>/clock_monitor.jsonl)")
    a = ap.parse_args()
    cpath = a.clock or os.path.join(a.campaign, "clock_monitor.jsonl")
    clock = Clock(load_clock(cpath)) if os.path.exists(cpath) else Clock({})
    runs = []
    for d in sorted(glob.glob(os.path.join(a.campaign, "*", "run.json"))):
        runs.append(analyze_run(os.path.dirname(d), clock))
    checks = []
    blocks = collections.defaultdict(dict)
    for r in runs:
        blocks[r["block"]][r["refresh"]] = r
    for b, arms in sorted(blocks.items()):
        if "periodic_discard" in arms and "periodic_reuse" in arms:
            same = arms["periodic_discard"]["probe_calendar"] == arms["periodic_reuse"]["probe_calendar"]
            checks.append(dict(block=b, check="same_P4_probe_calendar", ok=bool(same)))
    for r in runs:
        if r.get("clock_correction"):
            checks.append(dict(run=r["run_id"], check="no_future_values_clockcorr",
                               ok=r["used_values_from_future_clockcorr"] == 0
                               and r["ages_without_clock_estimate"] == 0))
            checks.append(dict(run=r["run_id"], check="no_future_values_raw (information)", ok=True,
                               raw_future=r["used_values_from_future"]))
        else:
            checks.append(dict(run=r["run_id"], check="no_future_values", ok=r["used_values_from_future"] == 0))
        checks.append(dict(run=r["run_id"], check="no_store_regression", ok=r["store_regressions"] == 0))
        checks.append(dict(run=r["run_id"], check="requests_reconciled",
                           ok=r["requests"] == r["decisions"] and r["requests_without_decision"] == 0))
        checks.append(dict(run=r["run_id"], check="bytes_accounted",
                           ok=bool(r["bytes_per_s"].get("telemetry_wire_ipv4_udp"))
                           and (r["refresh"] == "none" or bool(r["bytes_per_s"].get("probe_wire_both")))))
        checks.append(dict(run=r["run_id"], check="no_probe_in_none_arm",
                           ok=r["refresh"] != "none" or r["probing_requests"] == 0))
    res = dict(runs=runs, acceptance=checks, all_acceptance_ok=all(c["ok"] for c in checks))
    out = a.out or os.path.join(a.campaign, "refresh_summary.json")
    with open(out, "w") as f:
        json.dump(res, f, indent=1)
    fmt = "%-8s %-17s %5s %6s %7s %7s %5s %6s %7s %7s %6s %6s"
    print(fmt % ("block", "refresh", "n", "probes", "e2e", "e2e95", "miss", "regret", "age_ch", "B/s", "reuse", "tmo"))
    for r in sorted(runs, key=lambda r: (r["block"], r["refresh"])):
        g = lambda d, k="mean": d.get(k) if d else None
        print(fmt % (r["block"], r["refresh"], r["requests"], r["probing_requests"],
                     "%.1f" % g(r["e2e_ms"]) if g(r["e2e_ms"]) is not None else "-",
                     "%.1f" % g(r["e2e_ms"], "p95") if g(r["e2e_ms"], "p95") is not None else "-",
                     r["deadline_misses"],
                     "%.1f" % g(r["modelled_regret_true_cpu_ms"]) if g(r["modelled_regret_true_cpu_ms"]) is not None else "-",
                     "%.2f" % g(r["age_chosen_s"]) if g(r["age_chosen_s"]) is not None else "-",
                     "%.0f" % r["bytes_per_s"]["total_wire"] if r["bytes_per_s"].get("total_wire") else "-",
                     r["reuse"]["decisions_on_cached_probe"], r["probe_timeouts"]))
    print("acceptance:", "ALL OK" if res["all_acceptance_ok"] else [c for c in checks if not c["ok"]])


if __name__ == "__main__":
    main()
