"""Post hoc paired thinning of queue messages only. No new policy is deployed."""
import json
from statistics import mean

from experiments.continuum_v2.pcqs_work_review import E, Probe, ROOT


class Nested(Probe):
    def __init__(self, w, cfg):
        super().__init__(w, cfg)
        assert w.T == .25
        self.phases = {(n, ts): j % 4 for n in E.SITES for j, (ts, lost, noise) in enumerate(w.reports[n])}
        self.rows = []

    def on_request(self, t, i, f):
        choices = {}
        for n in E.SITES:
            site = self.sites[n]
            q_now = site.queue_len(t)
            work_now = max(0., site.free_at - t) * 1000
            ts, cpu, q, recv = self.hist[n][-1]
            assert recv <= t
            # Keep the very same last CPU sample at every queue resolution.
            svc = E.S.SITE_PROFILES[n]["svc"][self.w.klass] * E.svc_factor(n, cpu)
            rtt = self.w.rtt[n]
            vals = {"count_250": q * svc, "work_250": self.work[n, ts],
                    "count_now": q_now * svc, "work_now": work_now}
            seen = set()
            for stamp, _, count, delivered in reversed(self.hist[n]):
                phase = self.phases[n, stamp]
                if phase in seen:
                    continue
                assert delivered <= t
                seen.add(phase)
                vals["count_1_p%d" % phase] = count * svc
                vals["work_1_p%d" % phase] = self.work[n, stamp]
                if len(seen) == 4:
                    break
            assert len(seen) == 4
            for key, backlog in vals.items():
                choices.setdefault(key, {})[n] = E.J_of(rtt + svc + backlog, self.w.deadline)
        # Same path as Probe. Oracle costs for alternatives evaluated before dispatch.
        _, costs = self.oracle(t, f)
        super().on_request(t, i, f)
        reg = {key: costs[min(E.SITES, key=v.get)] - min(costs.values()) for key, v in choices.items()}
        assert reg["count_250"] == self.losses[-1]["LV"]
        assert reg["work_250"] == self.losses[-1]["exact_report"]
        row = {"BEST": self.losses[-1]["BEST"]}
        for k in ("count", "work"):
            for hz in ("250", "now"):
                row[k + "_" + hz] = reg[k + "_" + hz]
            row[k + "_1"] = mean(reg[k + "_1_p%d" % phase] for phase in range(4))
        self.rows.append(row)


def avg(rows):
    return {k: mean(x[k] for x in rows) for k in rows[0]}


def main():
    cfg = json.loads((ROOT / "configs/continuum_v2/e2_dev.json").read_text())
    published = json.loads((ROOT / "analysis/continuum_v2/e2_E2-S20261222.json").read_text())["cells"]
    cells, total = {}, 0
    for cid, d in sorted(cfg["cells"].items()):
        if d["cell"]["T"] != .25:
            continue
        seeds = []
        for i in range(d["n_seeds"]):
            sim = Nested(E.World(2000 + i, d["cell"]), d)
            sim.run()
            seeds.append(avg(sim.rows))
            total += 1
        cells[cid] = avg(seeds)
        assert abs(cells[cid]["BEST"] - published[cid]["R BEST@0-O_INST@0"]["diff"]) < 1e-8
    groups = {"all": avg(list(cells.values()))}
    for dem in ("low", "medium"):
        groups[dem] = avg([row for k, row in cells.items() if cfg["cells"][k]["cell"]["demand"] == dem])
    print(json.dumps(dict(seed_cell_runs=total, mean_regret_ms=groups, cells=cells), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
