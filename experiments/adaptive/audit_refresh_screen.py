#!/usr/bin/env python3
"""Independent audit of experiments/adaptive/refresh_screen.py (Aira, commit f32892b).  Exploratory.

Does not modify refresh_screen.py.  Re-runs its stream replay with per-decision outputs (a copy of
`stream()` instrumented to also return per-event arrays; its aggregates are asserted identical to
the original function) and computes:

  A1  message budget per policy (push messages + probe request/response pairs) and the
      cost-vs-messages frontier including faster periodic push (LV at T = 5 / 15 s);
  A2  where the reuse saving comes from: share of the P4-reuse vs P4-discard saving on decisions
      where the edge chosen without the probe value would be >= 95 % CPU (convex-cost region);
  A3  destination mix (which node is chosen / is oracle-best) -- is the Jetson ever relevant?
  A4  saving per matching (sensitivity, not a CI).
"""
import collections
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import refresh_screen as rs  # noqa: E402


def stream_events(cpu, curve, seed, period, points, cap, threshold, mode):
    """Copy of rs.stream with the same RNG/order of operations; also returns per-event arrays."""
    rng = np.random.default_rng(seed)
    ids = np.stack([rng.permutation(40) for _ in rs.NODES], axis=-1)
    phase = rng.integers(0, 4, size=(40, 3)) * period
    step = 4 * period
    row, node = np.arange(40), np.arange(3)
    cached = np.full_like(ids, -1)
    tokens = np.zeros(len(ids))
    state = np.zeros_like(ids, dtype=float)
    prev = np.full_like(ids, -1)
    ev = collections.defaultdict(list)
    for t in range(0, 1200, 4):
        obs = t - (t - phase) % step
        fresh = obs > prev
        state = np.where(fresh, np.where(prev < 0, cpu[node, ids, obs.clip(min=0)],
                                         .3 * cpu[node, ids, obs.clip(min=0)] + .7 * state), state)
        prev = np.maximum(prev, obs)
        if t < 600:
            continue
        if mode == "periodic_no_reuse":
            cached.fill(-1)
        seen = np.maximum(cached, obs)
        x = cpu[node, ids, seen]
        est = rs.cost(x, points, cap)
        best = est.argsort(axis=1, kind="stable")[:, 0]
        tokens = np.minimum(tokens + .25, 1.)
        if mode in ("periodic", "periodic_no_reuse", "every"):
            ask = np.ones(40, dtype=bool)
        elif mode == "lv":
            ask = np.zeros(40, dtype=bool)
        else:
            raise ValueError(mode)
        if mode != "every":
            ask &= tokens >= 1
            tokens -= ask
        cached[ask, :2] = t
        new = cpu[node, ids, np.maximum(cached, obs)]
        after = np.where(ask, rs.cost(new, points, cap).argmin(axis=1), best)
        actual = rs.cost(cpu[node, ids, t], points, cap)
        ev["cost"].append(actual[row, after] + threshold * ask)
        ev["ask"].append(ask)
        ev["switch"].append(best != after)
        ev["oracle"].append(actual.min(axis=1))
        ev["chosen"].append(after)
        ev["oracle_node"].append(actual.argmin(axis=1))
        ev["true_u_chosen"].append(cpu[node, ids, t][row, after])
        ev["edge_age_s"].append(((t - np.maximum(cached, obs)) / 4)[:, :2].max(axis=1))
    out = {k: np.concatenate(v) for k, v in ev.items()}
    ref = rs.stream(cpu, curve, seed, period, points, cap, threshold, mode)
    assert abs(out["cost"].mean() - ref["mean_ms"]) < 1e-9 and int(out["ask"].sum()) == ref["probe_pairs"], mode
    return out


def main():
    out_dir = Path("analysis/adaptive/refresh_screen_audit")
    out_dir.mkdir(parents=True, exist_ok=True)
    cpu = rs.load(rs.ARCHIVE)
    curve = rs.curves(cpu)
    res = {"note": "independent audit; exploratory; replay-modelled cost (ms), not measured latency"}
    pts, cap = 1300, False
    # A1 message frontier (per trio-second): push = 3/T msgs; each probe pair = 2 requests + 2 replies.
    front = []
    for T in (5, 15, 30):
        for probe in (6.1, 26.1):
            for mode in ("lv", "every", "periodic", "periodic_no_reuse"):
                c, pairs = [], []
                for seed in rs.SEEDS:
                    e = stream_events(cpu, curve, seed, T, pts, cap, probe, mode)
                    c.append(e["cost"].mean())
                    pairs.append(e["ask"].mean())
                front.append(dict(T_s=T, probe_ms=probe, mode=mode, mean_ms=float(np.mean(c)),
                                  push_msgs_per_s=3 / T, probe_msgs_per_s=4 * float(np.mean(pairs)),
                                  total_msgs_per_s=3 / T + 4 * float(np.mean(pairs))))
    res["A1_message_frontier_1300pts_v2"] = front
    # A2/A3/A4 at the headline scenario
    T, probe = 30, 6.1
    per = []
    sat_share, mix = [], collections.Counter()
    for seed in rs.SEEDS:
        a = stream_events(cpu, curve, seed, T, pts, cap, probe, "periodic")
        b = stream_events(cpu, curve, seed, T, pts, cap, probe, "periodic_no_reuse")
        lv = stream_events(cpu, curve, seed, T, pts, cap, probe, "lv")
        diff = b["cost"] - a["cost"]                          # > 0: reuse better
        sat = b["true_u_chosen"] >= 95
        per.append(dict(seed=seed, saving_ms=float(diff.mean()), decisions=int(len(diff)),
                        share_saving_from_no_reuse_choice_ge95=float(diff[sat].sum() / diff.sum()),
                        frac_decisions_no_reuse_choice_ge95=float(sat.mean()),
                        frac_reuse_worse=float((diff < -1e-9).mean()),
                        frac_reuse_better=float((diff > 1e-9).mean())))
        sat_share.append(per[-1]["share_saving_from_no_reuse_choice_ge95"])
        for name, e in (("lv", lv), ("p4_discard", b), ("p4_reuse", a)):
            for k, v in zip(*np.unique(e["chosen"], return_counts=True)):
                mix[(name, rs.NODES[k])] += int(v)
        for k, v in zip(*np.unique(lv["oracle_node"], return_counts=True)):
            mix[("oracle", rs.NODES[k])] += int(v)
    res["A2_A4_headline_T30_probe6.1_1300pts"] = per
    tot = collections.Counter()
    for (p, _), v in mix.items():
        tot[p] += v
    res["A3_destination_share"] = {p: {n: mix[(p, n)] / tot[p] for n in rs.NODES} for p in tot}
    (out_dir / "audit.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
