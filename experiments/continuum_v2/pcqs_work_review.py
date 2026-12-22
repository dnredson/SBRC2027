"""Post hoc E2 information ablation, open loop on the frozen BEST path. Run from repository root."""
import hashlib
import json
from pathlib import Path
from statistics import mean

from experiments.continuum_v2 import e2_sim as E

ROOT = Path(__file__).resolve().parents[2]


class Probe(E.Sim):
    def __init__(self, world, cfg):
        super().__init__(world, "OL", "BEST", best=cfg["best"], const=cfg["const"], rho=cfg["rho"])
        self.work = {}
        self.losses = []

    def push(self, t, kind, payload=None, prio=1):
        if kind == "deliver":
            # At enqueue time the simulator has processed arrivals through ts only.
            n, (ts, cpu, q) = payload
            ms = max(0., self.sites[n].free_at - ts) * 1000
            assert (q > 0) == (ms > 0)
            self.work[n, ts] = ms
        super().push(t, kind, payload, prio)

    def on_request(self, t, i, f):
        snap = self.snapshot(t)
        ref = self.rule_site("BEST", snap, t, 0.)
        costs = {}
        for s in snap["sites"]:
            n = s["site"]
            ts, cpu, q, delivered = self.hist[n][-1]
            assert ts <= delivered <= t and q == s["queue"]
            scale = E.svc_factor(n, cpu)
            svc = s["svc_idle_ms"][self.w.klass] * scale
            medium = s["svc_idle_ms"]["medium"] * scale
            rtt = s["rtt_ms"]
            site = self.sites[n]
            site.advance(t)
            # Keep the incoming class, observed CPU and path fixed in every comparison.
            # Diagnostic privileged values use exact preassigned job sizes, NOT deployable.
            for name, work, age in (
                    ("LV", q * svc, 0.),
                    ("medium_count", q * medium, 0.),
                    ("exact_report", self.work[n, ts], 0.),
                    ("LV_drain", q * svc, t - ts),
                    ("medium_count_drain", q * medium, t - ts),
                    ("exact_report_drain", self.work[n, ts], t - ts),
                    ("exact_now_drain", max(0., site.free_at - t) * 1000, 0.)):
                wait = max(0., work - (age * 1000 + rtt / 2 if name.endswith("_drain") else 0.))
                costs.setdefault(name, {})[n] = E.J_of(rtt + svc + wait, self.w.deadline)
        picks = {k: min(E.SITES, key=c.get) for k, c in costs.items()}
        assert picks["LV"] == self.rule_site("LV", snap, t, 0.)
        picks["BEST"] = ref
        vals = self.dispatch(t, i, f, ref, "ref")
        self.losses.append({k: vals[n] - min(vals.values()) for k, n in picks.items()})


def run_cell(cfg):
    rows = []
    for k in range(cfg["n_seeds"]):
        sim = Probe(E.World(2000 + k, cfg["cell"]), cfg)
        sim.run()
        rows.append({a: mean(x[a] for x in sim.losses) for a in sim.losses[0]})
    return {a: mean(x[a] for x in rows) for a in rows[0]}


def main():
    cfg = json.loads((ROOT / "configs/continuum_v2/e2_dev.json").read_text())
    assert hashlib.sha256(Path(E.__file__).read_bytes()).hexdigest() == cfg["code_sha"]
    published = json.loads((ROOT / "analysis/continuum_v2/e2_E2-S20261222.json").read_text())["cells"]
    assert set(published) == set(cfg["cells"])
    results = {}
    for cid, d in sorted(cfg["cells"].items()):
        row = run_cell(d)
        old = published[cid]["R BEST@0-O_INST@0"]
        assert d["n_seeds"] == old["n"] and abs(row["BEST"] - old["diff"]) < 1e-8, (cid, row["BEST"], old)
        results[cid] = row
    groups = {}
    for key, value in [("all", None), ("T", 0.25), ("T", 1), ("demand", "low"), ("demand", "medium")]:
        rows = [row for cid, row in results.items() if value is None or cfg["cells"][cid]["cell"][key] == value]
        groups[str(value or key)] = {k: mean(x[k] for x in rows) for k in rows[0]}
    print(json.dumps(dict(seed_cell_runs=sum(x["n_seeds"] for x in cfg["cells"].values()),
                          mean_regret_ms=groups, cells=results), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
