"""Independent cross-audit of the PCQS review (Aira, 3f4012d): queue-content x report-interval ablation on the
frozen E2 trajectories, re-implemented without the review's classes, plus arms that test alternative explanations.

Open loop, one step, on the BEST path of the frozen E2 (T = 0.25 s cells, evaluation seeds 2000+).
Every arm uses the same decision rule  J(rtt + svc_class(cpu) + backlog_estimate)  and the same CPU sample (last
250-ms report); only the queue information differs.  Arms (x = 250 ms report, 1 s = phase-thinned 250 ms reports,
averaged over the 4 phases as in the review, now = state at the decision instant, privileged):
  count_cls    q * svc(incoming class)                     (the review's 'count', E2 LV rule)
  count_med    q * svc(medium) = background mean size      (composition-corrected count, causal)
  count_comp   q * true mean size of the jobs in system    (PRIVILEGED composition: isolates count vs work)
  work         exact remaining work at the report          (PRIVILEGED sizes; the review's 'work')
  work_drain   max(0, work - age)                          (deterministic drain, no new arrivals)
  work_flow    max(0, work - age) + u_bg * age             (drain + expected background inflow, u_bg from config)
Aggregation: request mean within seed, seed mean within cell, equal-weight cells; stratified bootstrap over seeds.
Usage: python3 -m experiments.continuum_v2.pcqs_crossaudit > analysis/continuum_v2/pcqs_crossaudit.json
"""
import bisect
import hashlib
import json
import multiprocessing as mp
import os
import random
import sys
from statistics import mean

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
from experiments.continuum_v2 import e2_sim as E  # noqa: E402
from experiments.continuum_v2.e1_sim import Site  # noqa: E402

ARMS = ("count_cls", "count_med", "count_comp", "work", "work_drain", "work_flow")
SRC = ("250", "1", "now")
BOOT = 2000


class TSite(Site):
    """Same FIFO dynamics; additionally records (arrival, size, completion) of every processed job."""

    def __init__(self, name, bg):
        super().__init__(name, bg)
        self.jobs = []                       # (arrival, size, completion), completion nondecreasing

    def advance(self, t):
        while True:
            nx = self._next()
            if nx is None or nx[1][0] > t:
                return
            if nx[0] == "bg":
                a, size = nx[1]
                self.bi += 1
                rid = None
            else:
                a, _, size, rid = __import__("heapq").heappop(self.pending)
            self.free_at = max(a, self.free_at) + size
            self.comps.append(self.free_at)
            self.jobs.append((a, size, self.free_at))
            if rid is not None:
                self.done[rid] = self.free_at

    def state(self, t):
        """(count, remaining work s, mean size s of jobs in system) at t, from jobs arrived <= t only."""
        self.advance(t)
        k = bisect.bisect_right(self.comps, t)
        inside = self.jobs[k:]
        assert all(a <= t + 1e-12 for a, _, _ in inside), "future job in state"
        q = len(inside)
        work = max(0.0, self.free_at - t) if q else 0.0
        return q, work, (mean(s for _, s, _ in inside) if q else 0.0)


class Audit(E.Sim):
    def __init__(self, world, cfg):
        super().__init__(world, "OL", "BEST", best=cfg["best"], const=cfg["const"], rho=cfg["rho"])
        self.sites = {n: TSite(n, world.bg[n]) for n in E.SITES}
        self.rep = {}                        # (site, ts) -> (q, work_s, mean_size_s)
        self.phase = {(n, ts): j % 4 for n in E.SITES for j, (ts, _, _) in enumerate(world.reports[n])}
        mult = 1.0 if world.cell["load"] == "high" else 0.6
        self.rate = {n: E.MEAN_HIGH[n] * mult for n in E.SITES}
        self.rows = []

    def run(self):
        # wrap the report handler: record the true state at the report instant (it is what the agent would see)
        orig = self.push

        def push(t, kind, payload=None, prio=1):
            if kind == "deliver":
                n, (ts, cpu, q) = payload
                st = self.sites[n].state(ts)
                assert st[0] == q
                self.rep[n, ts] = st
            orig(t, kind, payload, prio)
        self.push = push
        return super().run()

    def estimates(self, n, t, stamp, q, work, msize, svc_cls, svc_med):
        age = t - stamp
        assert age >= -1e-12
        drained = max(0.0, work * 1e3 - age * 1e3)
        return dict(count_cls=q * svc_cls, count_med=q * svc_med, count_comp=q * msize * 1e3, work=work * 1e3,
                    work_drain=drained, work_flow=drained + self.rate[n] * svc_med * age)

    def on_request(self, t, i, f):
        if self.snapshot(t) is None:
            return super().on_request(t, i, f)
        _, costs = self.oracle(t, f)
        choice = {}
        for n in E.SITES:
            ts, cpu, q, recv = self.hist[n][-1]
            assert recv <= t + 1e-12
            scale = E.svc_factor(n, cpu)
            svc_cls = E.S.SITE_PROFILES[n]["svc"][self.w.klass] * scale
            svc_med = E.S.SITE_PROFILES[n]["svc"]["medium"] * scale
            rtt = self.w.rtt[n]
            est = {"250": self.estimates(n, t, ts, q, *self.rep[n, ts][1:], svc_cls, svc_med)}
            qn, wn, mn = self.sites[n].state(t)
            est["now"] = self.estimates(n, t, t, qn, wn, mn, svc_cls, svc_med)
            seen = {}
            for stamp, _, cq, rv in reversed(self.hist[n]):
                ph = self.phase[n, stamp]
                if ph not in seen:
                    seen[ph] = self.estimates(n, t, stamp, cq, *self.rep[n, stamp][1:], svc_cls, svc_med)
                if len(seen) == 4:
                    break
            if len(seen) < 4:
                return super().on_request(t, i, f)       # start of run: not all phases seen
            for p, e in seen.items():
                est["1p%d" % p] = e
            for src, e in est.items():
                for arm, b in e.items():
                    choice.setdefault((src, arm), {})[n] = E.J_of(rtt + svc_cls + b, self.w.deadline)
        best_c = min(costs.values())
        reg = {k: costs[min(E.SITES, key=v.get)] - best_c for k, v in choice.items()}
        row = {}
        for arm in ARMS:
            row["250:" + arm] = reg[("250", arm)]
            row["now:" + arm] = reg[("now", arm)]
            row["1:" + arm] = mean(reg[("1p%d" % p, arm)] for p in range(4))
        super().on_request(t, i, f)
        row["BEST"] = self.recs[-1]["J_pred"] - self.recs[-1]["oracle_J"]
        self.rows.append(row)


def run_seed(job):
    cid, d, seed = job
    sim = Audit(E.World(seed, d["cell"]), d)
    sim.run()
    return cid, seed, {k: mean(r[k] for r in sim.rows) for k in sim.rows[0]}, len(sim.rows)


def boot(per_cell, tag):
    cells = [v for v in per_cell if v]
    m = mean(mean(v) for v in cells)
    rnd = random.Random("pcqs-x-" + tag)
    bs = sorted(mean(mean(rnd.choice(v) for _ in v) for v in cells) for _ in range(BOOT))
    return dict(diff=m, ci95=[bs[int(.025 * BOOT)], bs[int(.975 * BOOT) - 1]], cells=len(cells))


def cluster_boot(per_cell_seed, profile_of, tag):
    """Equal-weight mean over cells; resamples SEED IDS jointly within a profile (cells that differ only in RTT
    share the exogenous world for a seed id), so the correlation between RTT levels is kept."""
    cells = sorted(per_cell_seed)
    m = mean(mean(per_cell_seed[c].values()) for c in cells)
    profs = {}
    for c in cells:
        profs.setdefault(profile_of(c), []).append(c)
    ids = {p: sorted({s for c in cs for s in per_cell_seed[c]}) for p, cs in profs.items()}
    rnd = random.Random("pcqs-cl-" + tag)
    bs = []
    for _ in range(BOOT):
        tot = []
        for p, cs in profs.items():
            draw = []                        # one shared stream of seed ids per profile
            for c in cs:
                need, v, k = len(per_cell_seed[c]), [], 0
                while len(v) < need:         # the first n_c draws this cell holds (cells keep their own n)
                    if k == len(draw):
                        draw.append(rnd.choice(ids[p]))
                    if draw[k] in per_cell_seed[c]:
                        v.append(per_cell_seed[c][draw[k]])
                    k += 1
                tot.append(mean(v))
        bs.append(mean(tot))
    bs.sort()
    return dict(diff=m, ci95=[bs[int(.025 * BOOT)], bs[int(.975 * BOOT) - 1]], cells=len(cells))


def e2_cluster_check():
    """Re-aggregates key frozen E2 pooled contrasts with the seed-cluster bootstrap (does not modify the E2 output)."""
    base = os.path.join(ROOT, "data/continuum_v2/e2/E2-S20261222")
    frozen = json.load(open(os.path.join(ROOT, "analysis/continuum_v2/e2_E2-S20261222.json")))["pooled"]
    keys = {"F_bayes BAYES@0.25-BEST@0": (("OL", "BAYES@0.25"), ("OL", "BEST@0")),
            "F_bayes BAYES@1-BEST@0": (("OL", "BAYES@1"), ("OL", "BEST@0")),
            "K1_OL PC@0.5-BEST@0": (("OL", "PC@0.5"), ("OL", "BEST@0")),
            "K2_CL PC@0.5-BEST@0": (("CL", "PC@0.5"), ("CL", "BEST@0")),
            "K2_CL EWMA@0.25-BEST@0": (("CL", "EWMA@0.25"), ("CL", "BEST@0")),
            "R BEST@0-O_INST@0": (("OL", "BEST@0"), ("OL", "O_INST@0"))}

    def val(run, mk):
        m, k = mk
        return run["OL"]["rules"][k]["J"] if m == "OL" else run[m][k]["J"]
    data = {}
    for cid in sorted(os.listdir(base)):
        for f in sorted(os.listdir(os.path.join(base, cid))):
            run = json.load(open(os.path.join(base, cid, f)))
            data.setdefault(cid, {})[run["seed"]] = run
    out = {}
    for name, (a, b) in keys.items():
        pcs = {c: {s: val(r, a) - val(r, b) for s, r in runs.items()} for c, runs in data.items()}
        cl = cluster_boot(pcs, lambda c: c.rsplit("-", 1)[0], name)
        out[name] = dict(frozen_stratified=frozen[name], seed_cluster=cl,
                         width_ratio=(cl["ci95"][1] - cl["ci95"][0]) / (frozen[name]["ci95"][1] - frozen[name]["ci95"][0]))
    return out


def main():
    cfg = json.load(open(os.path.join(ROOT, "configs/continuum_v2/e2_dev.json")))
    assert hashlib.sha256(open(E.__file__, "rb").read()).hexdigest() == cfg["code_sha"]
    jobs = [(cid, d, 2000 + k) for cid, d in sorted(cfg["cells"].items()) if d["cell"]["T"] == 0.25
            for k in range(d["n_seeds"])]
    os.nice(10)
    with mp.Pool(6) as pool:
        res = pool.map(run_seed, jobs)
    seeds = {}
    for cid, seed, row, n in res:
        seeds.setdefault(cid, {})[seed] = row
    keys = sorted(next(iter(next(iter(seeds.values())).values())))
    level = {cid: {k: mean(r[k] for r in s.values()) for k in keys} for cid, s in seeds.items()}

    def contrast(a, b, cells=None):
        cs = [c for c in seeds if cells is None or c in cells]
        return boot([[r[a] - r[b] for r in seeds[c].values()] for c in cs], a + b + str(cells))

    def inter(a250, b250, a1, b1, cells=None):
        cs = [c for c in seeds if cells is None or c in cells]
        return boot([[(r[a250] - r[b250]) - (r[a1] - r[b1]) for r in seeds[c].values()] for c in cs],
                    "i" + a250 + b250 + str(cells))
    dem = {d: [c for c in seeds if cfg["cells"][c]["cell"]["demand"] == d] for d in ("low", "medium")}
    out = dict(seed_cell_runs=len(res), cells=sorted(seeds), levels_all={k: mean(level[c][k] for c in level) for k in keys},
               levels_by_demand={d: {k: mean(level[c][k] for c in cs) for k in keys} for d, cs in dem.items()},
               contrasts={}, per_cell={})
    C = out["contrasts"]
    for grp, cs in (("all", None), ("low", dem["low"]), ("medium", dem["medium"])):
        g = C.setdefault(grp, {})
        for src in SRC:
            g["gain_work_vs_count_cls@" + src] = contrast(src + ":count_cls", src + ":work", cs)
            g["gain_work_vs_count_med@" + src] = contrast(src + ":count_med", src + ":work", cs)
            g["gain_work_vs_count_comp@" + src] = contrast(src + ":count_comp", src + ":work", cs)
            g["composition_cls_vs_med@" + src] = contrast(src + ":count_cls", src + ":count_med", cs)
            if src != "now":
                g["drain@" + src] = contrast(src + ":work", src + ":work_drain", cs)
                g["flow@" + src] = contrast(src + ":work", src + ":work_flow", cs)
                g["gain_flow_vs_count_med@" + src] = contrast(src + ":count_med", src + ":work_flow", cs)
        g["interaction_review(count_cls-work)@250-@1"] = inter("250:count_cls", "250:work", "1:count_cls", "1:work", cs)
        g["interaction_med(count_med-work)@250-@1"] = inter("250:count_med", "250:work", "1:count_med", "1:work", cs)
        g["interaction_flow(count_med-work_flow)@250-@1"] = inter("250:count_med", "250:work_flow", "1:count_med",
                                                                  "1:work_flow", cs)
    prof = lambda c: c.rsplit("-", 1)[0]  # noqa: E731
    out["cluster"] = {}
    for grp, cs in (("all", None), ("low", dem["low"]), ("medium", dem["medium"])):
        sel = [c for c in seeds if cs is None or c in cs]
        for name, (a250, b250, a1, b1) in (("interaction_review", ("250:count_cls", "250:work", "1:count_cls", "1:work")),
                                           ("interaction_med", ("250:count_med", "250:work", "1:count_med", "1:work")),
                                           ("interaction_flow", ("250:count_med", "250:work_flow", "1:count_med", "1:work_flow"))):
            pcs = {c: {s: (r[a250] - r[b250]) - (r[a1] - r[b1]) for s, r in seeds[c].items()} for c in sel}
            out["cluster"]["%s/%s" % (grp, name)] = cluster_boot(pcs, prof, grp + name)
    out["e2_cluster_check"] = e2_cluster_check()
    for c in seeds:
        out["per_cell"][c] = dict(n=len(seeds[c]), level=level[c],
                                  gain_review_250=level[c]["250:count_cls"] - level[c]["250:work"],
                                  gain_review_1=level[c]["1:count_cls"] - level[c]["1:work"],
                                  gain_med_250=level[c]["250:count_med"] - level[c]["250:work"],
                                  gain_med_1=level[c]["1:count_med"] - level[c]["1:work"],
                                  gain_flow_250=level[c]["250:count_med"] - level[c]["250:work_flow"],
                                  gain_flow_1=level[c]["1:count_med"] - level[c]["1:work_flow"])
    json.dump(out, sys.stdout, indent=1, sort_keys=True)


if __name__ == "__main__":
    main()
