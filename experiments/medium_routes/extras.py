"""Descriptive complements to screen.py (registered before the collection; no decision depends on them).

Reads the campaign directory directly (read-only) and reports, per block and destination:
  - server-side queue: median/p95 of queue_mono_ms (worker monotonic clock) and the count of requests that found
    another request in flight at the worker (inflight_at_arrival > 1);
  - service: median/p95 of exec_mono_ms;
  - per-request winner transitions among complete paired triplets (consecutive IDs), as a rate;
  - paired mean difference per destination between the high and low scheduled Pi regime (high - low);
  - failures and deadline violations with explicit denominators (all planned requests of the arm).
usage: extras.py <campaign-dir> <screen-summary.json>
"""
import json
import math
import os
import sys

NODES = ("mist-ros", "fog-jetson", "cloud-luffyub")


def q(xs, p):
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    k = (len(xs) - 1) * p
    lo, hi = int(k), min(int(k) + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


def jl(path):
    with open(path) as f:
        return [json.loads(x) for x in f if x.strip()]


def main():
    camp, summ = sys.argv[1], json.load(open(sys.argv[2]))
    order = json.load(open(os.path.join(camp, "order.json")))
    per = {}
    lat = {}
    for rid in order:
        d = os.path.join(camp, rid)
        run = json.load(open(os.path.join(d, "run.json")))["run"]
        b, n = run["block"], run["fixed_node"]
        req = {x["req_id"]: x for x in jl(os.path.join(d, "requests.jsonl"))}
        dec = {x["req_id"]: x for x in jl(os.path.join(d, "decisions.jsonl"))}
        ok = [dec[k] for k in dec if dec[k].get("ok")]
        per.setdefault(b, {})[n] = dict(
            planned=len(req), failures=sum(not x["ok"] for x in req.values()),
            deadline_violations=sum((not x["ok"]) or x["e2e_mono_ms"] > x["deadline_ms"] for x in req.values()),
            service_median_ms=q([x.get("exec_mono_ms") for x in ok], .5),
            service_p95_ms=q([x.get("exec_mono_ms") for x in ok], .95),
            queue_mono_median_ms=q([x.get("queue_mono_ms") for x in ok], .5),
            queue_mono_p95_ms=q([x.get("queue_mono_ms") for x in ok], .95),
            worker_overlap=sum((x.get("inflight_at_arrival") or 0) > 1 for x in ok),
            e2e_max_ms=max((x["e2e_mono_ms"] for x in req.values() if x["ok"]), default=None))
        lat.setdefault(b, {})[n] = {k: (x["e2e_mono_ms"] if x["ok"] else None) for k, x in req.items()}
    trans = {}
    for b, byn in lat.items():
        ids = sorted(set.intersection(*(set(v) for v in byn.values())), key=lambda k: (str(type(k)), k))
        winners = []
        for k in ids:
            row = {n: byn[n][k] for n in NODES}
            if None in row.values():
                winners.append(None)
                continue
            best = min(row.values())
            w = [n for n in NODES if row[n] == best]
            winners.append(w[0] if len(w) == 1 else "tie")
        pairs = [(x, y) for x, y in zip(winners, winners[1:]) if x and y]
        trans[b] = dict(consecutive_pairs=len(pairs), transitions=sum(x != y for x, y in pairs),
                        rate=(sum(x != y for x, y in pairs) / len(pairs)) if pairs else None)
    regime = {}
    for b, g in summ["paired"].items():
        if g.get("low") and g.get("high"):
            regime[b] = {n: g["high"]["mean_ms"][n] - g["low"]["mean_ms"][n] for n in NODES}
            regime[b]["n_low"], regime[b]["n_high"] = g["low"]["n"], g["high"]["n"]
    out = dict(per_run=per, winner_transitions=trans, regime_high_minus_low_ms=regime)
    print(json.dumps(out, indent=2, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
