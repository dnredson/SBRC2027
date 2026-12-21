"""Summarise testbed runs (one row per run).  Runs on the desktop.

Binding quality uses the independent ground-truth stream: at each dispatch the
latest truth sample (<= t_dispatch) of every node gives the true cost factor
1/(speed*(1-u)); 'excess_cost' = chosen / best - 1.  Response time is measured
at the controller (t_complete - t_arrival) and end-to-end at the generator.
Requests are correlated within a run: the run (not the request) is the unit of
replication in any inferential analysis.
"""
import argparse
import bisect
import csv
import json
import os


def jl(path):
    if not os.path.exists(path):
        return []
    with open(path) as f:
        return [json.loads(l) for l in f if l.strip()]


def q(values, p):
    v = sorted(x for x in values if x is not None)
    if not v:
        return None
    k = (len(v) - 1) * p
    lo = int(k)
    hi = min(lo + 1, len(v) - 1)
    return v[lo] + (v[hi] - v[lo]) * (k - lo)


def summarise(run_dir):
    meta = json.load(open(os.path.join(run_dir, "run.json")))
    run = meta["run"]
    nodes = {n["name"]: n for n in json.load(open(os.path.join(run_dir, "nodes.json")))}
    dec = jl(os.path.join(run_dir, "decisions.jsonl"))
    req = jl(os.path.join(run_dir, "requests.jsonl"))
    tel = jl(os.path.join(run_dir, "telemetry.jsonl"))
    truth = {}
    for name in nodes:
        rows = sorted(jl(os.path.join(run_dir, "truth", "truth-%s.jsonl" % name)), key=lambda r: r["ts"])
        truth[name] = ([r["ts"] for r in rows], [r["cpu"] for r in rows])
    ok = [d for d in dec if d.get("ok")]
    rt = [(d["t_complete"] - d["t_arrival"]) * 1e3 for d in ok]
    e2e = [(r["t_reply"] - r["t_gen"]) * 1e3 for r in req if r.get("ok")]
    dcomp = [(d["t_decision_computed"] - d["t_decision_start"]) * 1e6 for d in dec]
    age_app = [d.get("age_at_application_s") for d in dec]
    excess, truth_age = [], []
    for d in dec:
        costs = {}
        for name, (ts, cpu) in truth.items():
            i = bisect.bisect_right(ts, d["t_dispatch"]) - 1 if "t_dispatch" in d else -1
            if i < 0:
                break
            u = min(100.0, max(0.0, cpu[i]))
            costs[name] = 1.0 / (nodes[name].get("speed", 1.0) * max(0.05, 1 - u / 100.0))
            if name == d["node"]:
                truth_age.append(d["t_dispatch"] - ts[i])
        if len(costs) == len(nodes):
            excess.append(costs[d["node"]] / min(costs.values()) - 1.0)
    delay = [(t["recv_ts"] - t["send_ts"]) * 1e3 for t in tel]
    # ---- telemetry budget actually observed at the controller (payload, + UDP/IPv4 headers, + Ethernet framing)
    span = (max(t["recv_ts"] for t in tel) - min(t["recv_ts"] for t in tel)) if len(tel) > 1 else float("nan")
    payload = sum(t.get("_payload_bytes", len(json.dumps({k: v for k, v in t.items() if not k.startswith("_") and
                                                          k not in ("recv_ts", "accepted")}, separators=(",", ":"))))
                  for t in tel)
    budget = dict(telemetry_payload_Bps=payload / span if span == span and span > 0 else None)
    budget["telemetry_wire_Bps_ipv4_udp"] = (payload + 28 * len(tel)) / span if span == span and span > 0 else None
    budget["telemetry_wire_Bps_ethernet"] = (payload + (28 + 38) * len(tel)) / span if span == span and span > 0 else None
    budget["telemetry_msgs_per_s"] = len(tel) / span if span == span and span > 0 else None
    # ---- failure taxonomy: infrastructure vs outcome of the strategy (kept as results)
    infra_markers = ("ConnectionRefused", "ConnectionReset", "BrokenPipe", "No route", "Name or service")
    tax = dict(infra_failures=0, worker_timeouts=0, other_failures=0, deadline_misses=0, with_deadline=0)
    for dd in dec:
        err = dd.get("error") or ""
        if not dd.get("ok"):
            if any(m in err for m in infra_markers):
                tax["infra_failures"] += 1
            elif "timed out" in err or "Timeout" in err:
                tax["worker_timeouts"] += 1
            else:
                tax["other_failures"] += 1
        if dd.get("deadline_ms") is not None:
            tax["with_deadline"] += 1
            rt_ms = (dd["t_complete"] - dd["t_arrival"]) * 1e3
            if not dd.get("ok") or rt_ms > dd["deadline_ms"]:
                tax["deadline_misses"] += 1
    tax["deadline_miss_rate"] = tax["deadline_misses"] / tax["with_deadline"] if tax["with_deadline"] else None
    lost = len(req) - sum(1 for r in req if r.get("ok") is not None)
    tax["requests_without_reply"] = lost
    # ---- decider (LLM) cost, separated from service execution
    dz = [dd["decider"] for dd in dec if dd.get("decider")]
    dec_stats = {}
    if dz:
        dec_stats = dict(decider_calls=len(dz), decider_fallbacks=sum(1 for x in dz if x.get("fallback_used")),
                         decider_wall_p50_ms=q([x.get("wall_ms") for x in dz], .5),
                         decider_wall_p95_ms=q([x.get("wall_ms") for x in dz], .95),
                         decider_inference_p50_ms=q([x.get("inference_ms") for x in dz], .5),
                         decider_queue_p50_ms=q([x.get("queue_and_overhead_ms") for x in dz], .5))
    svc = [(dd["t_exec_end"] - dd["t_exec_start"]) * 1e3 for dd in dec if "t_exec_end" in dd]
    share = {n: sum(1 for d in dec if d["node"] == n) / max(1, len(dec)) for n in nodes}
    return dict(run_id=run["run_id"], block=run["block"], policy=run["policy"], interval_s=run["interval_s"],
                loss=run.get("loss"), extra_delay_ms=run.get("extra_delay_ms"),
                decision_delay_s=run.get("decision_delay_s"), inflight_weight=run.get("inflight_weight",
                                                                                     run.get("inflight_pp")),
                requests=len(req), decisions=len(dec), ok_rate=len(ok) / max(1, len(dec)),
                rt_p50_ms=q(rt, .5), rt_p95_ms=q(rt, .95), rt_p99_ms=q(rt, .99),
                e2e_p50_ms=q(e2e, .5), e2e_p99_ms=q(e2e, .99),
                decision_compute_p50_us=q(dcomp, .5), decision_compute_p99_us=q(dcomp, .99),
                age_at_application_p50_s=q(age_app, .5), age_at_application_p95_s=q(age_app, .95),
                excess_cost_mean=sum(excess) / len(excess) if excess else None, excess_cost_p95=q(excess, .95),
                truth_staleness_p50_s=q(truth_age, .5),
                telemetry_msgs=len(tel), telemetry_delay_p50_ms=q(delay, .5), telemetry_delay_p95_ms=q(delay, .95),
                service_exec_p50_ms=q(svc, .5), **budget, **tax, **dec_stats,
                **{"share_" + n: round(v, 3) for n, v in share.items()})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("campaign")
    parser.add_argument("--out", default="")
    args = parser.parse_args()
    rows = []
    for name in sorted(os.listdir(args.campaign)):
        d = os.path.join(args.campaign, name)
        if os.path.isdir(d) and os.path.exists(os.path.join(d, "DONE")):
            rows.append(summarise(d))
    keys = []
    for r in rows:
        keys += [k for k in r if k not in keys]
    out = args.out or os.path.join(args.campaign, "summary.csv")
    with open(out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)
    for r in rows:
        print("%-15s ld=%-4s dd=%-4s n=%5d ok=%.3f rt p50/p95/p99=%7.1f/%8.1f/%8.1f ms  excess=%.3f  age_app_p50=%.2fs  "
              "dec=%.1fus" % (r["policy"], r["loss"], r["decision_delay_s"], r["decisions"], r["ok_rate"],
                              r["rt_p50_ms"] or -1, r["rt_p95_ms"] or -1, r["rt_p99_ms"] or -1,
                              r["excess_cost_mean"] if r["excess_cost_mean"] is not None else -1,
                              r["age_at_application_p50_s"] or -1, r["decision_compute_p50_us"] or -1))


if __name__ == "__main__":
    main()
