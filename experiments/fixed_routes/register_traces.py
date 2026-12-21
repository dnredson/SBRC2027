#!/usr/bin/env python3
"""Fixed-route diagnostic: regenerate and register the exogenous traces of every seed BEFORE collection.

For each block of the matrix (one exo_seed per block) writes, under <out>/seed-<exo>/:
  arrivals.json             reqgen trace (rate, duration, demand, seed=exo, periodic arrivals, deadlines)
  load-<node>.json          e06b schedule per node exactly as campaign.py invokes loadgen
                            (seed = exo*100 + node index, device = node name, warmup+duration+cooldown s)
plus <out>/SHA256SUMS and <out>/summary.json (realised ranges, per-seed distinctness checks).
Fails if two seeds give an identical trace for the same node or if a seed was used by an earlier campaign.

Usage: register_traces.py --matrix configs/testbed/matrix.fixed-routes.json --nodes mist-ros,fog-jetson,cloud-luffyub
       --out analysis/fixed-routes/registered
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
from freshbind.testbed.reqgen import make_trace  # noqa: E402

USED_EXO_SEEDS = {7301, 9001}      # refresh pilot, earlier testbed matrices (E0.6b used schedule seed 301)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--matrix", required=True)
    ap.add_argument("--nodes", required=True, help="node names in inventory order (index = seed offset)")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    m = json.load(open(a.matrix))
    nodes = a.nodes.split(",")
    fx = m["fixed"]
    seeds = []
    for b in m["blocks"]:
        s = b.get("fixed", {}).get("exo_seed", fx.get("exo_seed"))
        if s not in seeds:
            seeds.append(s)
    clash = USED_EXO_SEEDS & set(seeds)
    if clash:
        raise SystemExit("seed(s) already used: %s" % sorted(clash))
    dl = json.load(open(os.path.join(ROOT, fx["deadlines"]))) if fx.get("deadlines") else None
    total = fx["warmup_s"] + fx["duration_s"] + fx["cooldown_s"]
    os.makedirs(a.out, exist_ok=True)
    sums, summary, seen = [], {}, {}
    for s in seeds:
        d = os.path.join(a.out, "seed-%d" % s)
        os.makedirs(d, exist_ok=True)
        files = {"arrivals.json": make_trace(fx["rate"], fx["duration_s"], fx["demand"], s, deadlines=dl,
                                             arrivals=fx.get("arrivals", "poisson"))}
        info = dict(arrivals=len(files["arrivals.json"]))
        for i, n in enumerate(nodes):
            dyn, level, amp = fx["e06b_load"][n]
            # exactly the loadgen invocation of campaign.py (generator e06b), via its --emit-trace output
            out = subprocess.check_output([sys.executable, os.path.join(ROOT, "freshbind/testbed/loadgen.py"),
                                           "--generator", "e06b", "--profile", dyn, "--intensity", str(level),
                                           "--amp-pp", str(amp), "--device", n, "--seed", str(s * 100 + i),
                                           "--duration", str(total), "--emit-trace"], universal_newlines=True)
            obj = json.loads(out)
            tr = obj["trace"]
            files["load-%s.json" % n] = obj
            meas = tr[fx["warmup_s"]:fx["warmup_s"] + fx["duration_s"]]
            hi = sum(1 for v in meas if v >= float(level)) / float(len(meas))
            info[n] = dict(min=min(tr), max=max(tr), mean=round(sum(tr) / len(tr), 2),
                           measured_window_share_at_or_above_level=round(hi, 3))
        for name, obj in sorted(files.items()):
            raw = json.dumps(obj).encode()
            h = hashlib.sha256(raw).hexdigest()
            if name != "arrivals.json" and h in seen.get(name, {}):
                raise SystemExit("identical trace %s for seeds %s and %s" % (name, seen[name][h], s))
            seen.setdefault(name, {})[h] = s
            with open(os.path.join(d, name), "wb") as f:
                f.write(raw)
            sums.append("%s  seed-%d/%s" % (h, s, name))
        summary[str(s)] = info
    with open(os.path.join(a.out, "SHA256SUMS"), "w") as f:
        f.write("\n".join(sums) + "\n")
    json.dump(summary, open(os.path.join(a.out, "summary.json"), "w"), indent=1, sort_keys=True)
    print(json.dumps(summary, indent=1, sort_keys=True))


if __name__ == "__main__":
    main()
