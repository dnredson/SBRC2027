"""Cross-audit of the independent E1 review (Aira, commit ca3a756).  Offline; frozen E1 data and code untouched.

Written WITHOUT reusing the review's classes.  Methods deliberately differ from the review where possible:
  rates        recomputed per seed from the raw call logs, with three explicit exposures
  occupancy    decider busy fraction from (t_ctx, wall) intervals; overlap check; what GPU data exists
  schedules    controls re-run with a tracer that records (t_ctx, trace_len) at each refresh
  exhaustion   classified by whether a zero-latency decision was ever USED by a request
  fixed-sched  independent replay: the order of same-instant telemetry vs refresh is resolved by trying
               both orders and keeping the one whose prompt hash matches the logged prompt
  Delta split  history / within-run drift recomputed from fresh O_d runs
python3 -m experiments.continuum_v2.e1_crossaudit > analysis/continuum_v2/e1_crossaudit.json
"""
import hashlib
import heapq
import json
import os
import random
from statistics import mean

from experiments.continuum_v2 import e1_analyze as A
from experiments.continuum_v2 import e1_sim as E

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DATA = os.path.join(ROOT, "data/continuum_v2/e1/E1-S20261222")
SEEDS = (201, 202, 203)
W0, W1 = E.WARMUP_S, E.WARMUP_S + E.DURATION_S
FROZEN = {"e1_sim.py": "c827bc35fd988084", "e1_analyze.py": "0a0f2834029ea983"}   # prefixes registered at f150050


def load(pol, seed):
    with open(os.path.join(DATA, "%s-seed%d.json" % (pol, seed))) as f:
        return json.load(f)


def sha16(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()[:16]


# ------------------------------------------------------------------ 1. rates and exposures
def rates():
    out = {}
    for gate in ("ttl", "ctx", "unc", "sync"):
        pol = "LLM_sync" if gate == "sync" else "A_LLM_" + gate
        per = {}
        for s in SEEDS:
            r = load(pol, s)
            calls, n = r["calls"], len(r["records"])
            win = [c for c in calls if W0 <= c["t_ctx"] < W1]
            per[s] = dict(calls=len(calls), warmup=sum(c["t_ctx"] < W0 for c in calls),
                          cooldown=sum(c["t_ctx"] >= W1 for c in calls), in_window=len(win), requests=n,
                          first_ctx=min(c["t_ctx"] for c in calls), last_ctx=max(c["t_ctx"] for c in calls))
        tot = {k: sum(p[k] for p in per.values()) for k in ("calls", "warmup", "cooldown", "in_window", "requests")}
        out[gate] = dict(per_seed=per, totals=tot,
                         published_formula_hz=tot["calls"] / (E.WARMUP_S + E.DURATION_S),
                         all_calls_per_s_of_run=tot["calls"] / (len(SEEDS) * (E.WARMUP_S + E.DURATION_S)),
                         window_starts_per_s=tot["in_window"] / (len(SEEDS) * E.DURATION_S),
                         window_starts_per_request=tot["in_window"] / tot["requests"])
    return out


# ------------------------------------------------------------------ 2. occupancy vs GPU
def occupancy():
    out = {}
    for pol in ("LLM_sync", "A_LLM_ttl", "A_LLM_ctx", "A_LLM_unc"):
        per = {}
        for s in SEEDS:
            calls = sorted(load(pol, s)["calls"], key=lambda c: c["t_ctx"])
            overl = sum(b["t_ctx"] < a["t_ctx"] + a["wall_ms"] / 1e3 - 1e-9 for a, b in zip(calls, calls[1:]))
            busy_win = 0.0
            for c in calls:
                a, b = c["t_ctx"], c["t_ctx"] + c["wall_ms"] / 1e3
                busy_win += max(0.0, min(b, W1) - max(a, W0))
            per[s] = dict(overlaps=overl, busy_fraction_in_window=busy_win / E.DURATION_S,
                          fields=sorted(set().union(*[c.keys() for c in calls])))
        out[pol] = per
    return out


# ------------------------------------------------------------------ 3/4. schedules of the original controls
class Tracer(E.Sim):
    def __init__(self, *a, **k):
        E.Sim.__init__(self, *a, **k)
        self.log = []

    def ant_decide(self, t_ctx, snap):
        self.log.append((t_ctx, len(self.latency_trace)))
        return E.Sim.ant_decide(self, t_ctx, snap)


def schedules(heur):
    out = {}
    for gate, ctrls in (("ttl", ("A_O_ttl", "A_H_ttl")), ("ctx", ("A_O_ctx",)), ("unc", ("A_O_unc",))):
        for s in SEEDS:
            src = load("A_LLM_" + gate, s)
            src_t = [c["t_ctx"] for c in src["calls"]]
            for ctrl in ctrls:
                sim = Tracer(E.World(s), E.POLICIES[ctrl], heur, latency_trace=[c["wall_ms"] for c in src["calls"]])
                recs = sim.run()
                same_records = recs == load(ctrl, s)["records"]
                ctl_t = [t for t, _ in sim.log]
                zero = [t for t, n in sim.log if n == 0]
                last_req = max(r["t_req"] for r in recs)
                used_zero = sum(1 for r in recs if r["src"].startswith("cache_") and
                                any(abs((r["t_dispatch"] - r["age_at_use_s"]) - z) < 1e-9 for z in zero))
                common = len(set(map(lambda x: round(x, 9), src_t)) & set(map(lambda x: round(x, 9), ctl_t)))
                out["%s_%d" % (ctrl, s)] = dict(
                    reproduces_published=same_records, source_refreshes=len(src_t), control_refreshes=len(ctl_t),
                    identical_schedule=src_t == ctl_t, common_instants=common,
                    trace_exhausted=len(zero), exhausted_before_last_request=sum(z <= last_req for z in zero),
                    requests_served_by_zero_latency_decision=used_zero)
    return out


# ------------------------------------------------------------------ 5. independent fixed-schedule replay
class Imposed(E.Sim):
    """Refreshes at the LLM run's instants, decisions available at the LLM run's availability instants,
    cache-or-fallback per request as in the LLM run; the decider and the queues are the control's own.
    Same-instant ordering: refresh events carry a priority chosen per instant (before/after deliveries)."""

    def __init__(self, seed, src, heur, decider, order):
        E.Sim.__init__(self, E.World(seed), dict(kind="imposed"), heur)
        self.decider, self.order = decider, order
        self.calls_src = src["calls"]
        self.use = {r["rid"]: (r["src"], r.get("t_avail")) for r in src["records"]}
        self.ready = {}
        self.prompts = {}

    def on_request(self, t, i, f):
        self.o_arrival[i] = self.oracle_site(t, f)
        src, avail = self.use[i]
        if src.startswith("cache_"):
            site, tctx = self.ready[avail]
            tag = {"stale_oracle": "oracle"}.get(self.decider, self.decider)   # published naming
            self.dispatch(t, i, t, f, site, "cache_" + tag, t_ctx=tctx, extra=dict(t_avail=avail))
        else:
            snap = self.snapshot(t)
            self.dispatch(t, i, t, f, E.site_of(snap, E.heuristic_label(self.heur, snap)), "fallback_heur")


def _imposed_step(sim, t, k):
    c = sim.calls_src[k]
    snap = sim.snapshot(t)
    prompt = E.S.render(snap, E.LLM_INFO, E.ST.uncertainty_hints(snap))
    sim.prompts[k] = hashlib.sha256(prompt.encode()).hexdigest()[:16] == c["prompt_sha"]
    if sim.decider == "llm":
        site = E.site_of(snap, c["label"])
    elif sim.decider == "stale_oracle":
        site = sim.oracle_site(t, 1.0)[0]
    else:
        site = E.site_of(snap, E.heuristic_label(sim.heur, snap))
    sim.ready[t + c["wall_ms"] / 1e3] = (site, t)


_orig_run = E.Sim.run


def _run_with_imposed(self):
    if not isinstance(self, Imposed):
        return _orig_run(self)
    # identical to Sim.run except for the extra event kind; implemented by intercepting heappop order
    w = self.w
    for n in E.SITES:
        for ts, lost, noise in w.reports[n]:
            if not lost:
                self.push(ts, "report", (n, noise))
    for i, (t, f) in enumerate(w.requests):
        self.push(t, "req", (i, f))
    while self.ev:
        t, _, ev, pl = heapq.heappop(self.ev)
        if t > w.end:
            break
        if ev == "report":
            n, noise = pl
            q = self.sites[n].queue_len(t)
            cpu = min(99.0, max(1.0, w.cpu_at(n, t) + noise))
            self.push(t + E.REPORT_DELAY_S, "deliver", (n, (t, cpu, q)))
        elif ev == "deliver":
            self.tel.deliver(pl[0], pl[1])
        elif ev == "req":
            self.on_request(t, *pl)
        elif ev == "imp_refresh":
            _imposed_step(self, t, pl)
    for s in self.sites.values():
        s.advance(float("inf"))
    for r in self.recs:
        n = r["site"]
        comp = self.sites[n].done[r["rid"]]
        e2e = (comp + w.rtt[n] / 2e3 - r["t_req"]) * 1e3
        r.update(e2e_ms=e2e, J=E.J_of(e2e), miss=e2e > E.DEADLINE_MS)
    return self.recs


Imposed.run = lambda self: (_seed_events(self), _run_with_imposed(self))[1]


def _seed_events(self):
    for k, c in enumerate(self.calls_src):
        pr = -1 if self.order.get(k, "after") == "before" else 10 ** 12
        heapq.heappush(self.ev, (c["t_ctx"], pr, "imp_refresh", k))


def resolve_order(seed, src, heur):
    """Per refresh, find the same-instant order that reproduces the logged prompt (LLM decider)."""
    order = {}
    for _ in range(3):                      # fixed point: an order choice only affects its own instant
        sim = Imposed(seed, src, heur, "llm", order)
        sim.run()
        bad = [k for k, ok in sim.prompts.items() if not ok]
        if not bad:
            return order, sim
        for k in bad:
            order[k] = "before" if order.get(k, "after") == "after" else "after"
    return order, sim


def fixed_schedule(heur):
    out, runs = {}, {}
    for s in SEEDS:
        for pol in ("H_imm", "A_LLM_ttl", "A_LLM_ctx", "A_LLM_unc", "A_O_ttl", "A_H_ttl"):
            runs[(pol, s)] = load(pol, s)
    for gate in ("ttl", "ctx", "unc"):
        rec = {}
        for s in SEEDS:
            src = runs[("A_LLM_" + gate, s)]
            order, sim = resolve_order(s, src, heur)
            llm_ok = sim.recs == src["records"]
            rec[s] = dict(before_instants=sum(v == "before" for v in order.values()),
                          prompts_all_match=all(sim.prompts.values()), llm_replay_identical=llm_ok)
            for dec in ("heur", "stale_oracle"):
                got = Imposed(s, src, heur, dec, order).run()
                runs[("X_%s_%s" % (dec, gate), s)] = dict(records=got)
                if gate == "ttl":
                    ref = runs[("A_H_ttl" if dec == "heur" else "A_O_ttl", s)]["records"]
                    rec[s]["%s_equals_published_ttl_control" % dec] = got == ref
        out[gate] = dict(per_seed=rec,
                         mean_J={k: mean(r["J"] for s in SEEDS for r in runs[(k, s)]["records"])
                                 for k in ("A_LLM_" + gate, "X_heur_" + gate, "X_stale_oracle_" + gate)},
                         heur_minus_llm=A.paired_diff_ci(runs, "X_heur_" + gate, "A_LLM_" + gate, SEEDS),
                         heur_minus_stale_oracle=A.paired_diff_ci(runs, "X_heur_" + gate,
                                                                  "X_stale_oracle_" + gate, SEEDS),
                         heur_minus_immediate=A.paired_diff_ci(runs, "X_heur_" + gate, "H_imm", SEEDS))
    return out


# ------------------------------------------------------------------ 6. Delta split
def delta_split(heur):
    out = {}
    for s in SEEDS:
        base = mean(r["phi_dispatch"] for r in load("O_inst", s)["records"])
        rows = {}
        for d in E.ORACLE_DELAYS_MS:
            rr = load("O_d%d" % d, s)["records"]
            arr = mean(r["oracle_inst_J"] for r in rr)
            dis = mean(r["phi_dispatch"] for r in rr)
            rows[d] = dict(delta_published=base - dis, history=base - arr, within_run=arr - dis)
        out[s] = rows
    return out


def main():
    for name, pre in FROZEN.items():
        assert sha16(os.path.join(ROOT, "experiments/continuum_v2", name)) == pre, name
    with open(os.path.join(DATA, "meta.json")) as f:
        heur = json.load(f)["heur"]
    random.seed(0)
    res = dict(frozen_code_ok=True, rates=rates(), occupancy=occupancy(), schedules=schedules(heur),
               fixed_schedule=fixed_schedule(heur), delta_split=delta_split(heur))
    print(json.dumps(res, indent=1, sort_keys=True))


if __name__ == "__main__":
    main()
