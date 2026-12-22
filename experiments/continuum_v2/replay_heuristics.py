"""Heuristic families on the frozen exploratory snapshot set, at decision delays 0/50/100/250/1000 ms.

Hindsight fixed references are fitted on the TRAIN set (seed 2) and evaluated on the BENCH set (seed 1).
python3 experiments/continuum_v2/replay_heuristics.py > analysis/continuum_v2/replay_heuristics.json
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from freshbind.continuum import strategies as S  # noqa: E402
from freshbind.continuum.snapshot import oracle_label, score  # noqa: E402

DELAYS = (0.0, 50.0, 100.0, 250.0, 1000.0)

if __name__ == "__main__":
    bench = json.load(open("data/continuum_v2/snapshots/bench.json"))["snapshots"]
    train = json.load(open("data/continuum_v2/snapshots/train.json"))["snapshots"]
    pols = dict(S.HEURISTICS)
    pols["best_fixed"] = S.fixed_choice(S.fit_best_fixed(train))
    pols["best_fixed_class"] = S.fixed_choice(S.fit_best_fixed(train, True), True)
    pols["round_robin"] = S.RoundRobin().choose
    out = dict(snapshots="data/continuum_v2/snapshots/bench.json", synthetic=True, exploratory=True,
               fixed_tables=dict(all=S.fit_best_fixed(train), per_class=S.fit_best_fixed(train, True)), policies={})
    best0 = {s["id"]: score(s, oracle_label(s))["objective"] for s in bench}
    for name, f in pols.items():
        t0 = time.perf_counter()
        ch = [f(s)[0] for s in bench]
        us = (time.perf_counter() - t0) / len(bench) * 1e6
        row = dict(decision_us=round(us, 1), accuracy_vs_oracle=sum(c == oracle_label(s) for s, c in zip(bench, ch)) / len(bench))
        for d in DELAYS:
            sc = [score(s, c, d) for s, c in zip(bench, ch)]
            row["d%d" % d] = dict(regret=sum(x["objective"] - best0[s["id"]] for x, s in zip(sc, bench)) / len(bench),
                                  miss=sum(x["miss"] for x in sc) / len(bench),
                                  by_class={k: sum(x["objective"] - best0[s["id"]] for x, s in zip(sc, bench) if s["klass"] == k)
                                            / max(1, sum(1 for s in bench if s["klass"] == k)) for k in ("low", "medium")})
        out["policies"][name] = row
    print(json.dumps(out, indent=1, sort_keys=True))
