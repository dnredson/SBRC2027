"""E1 - exploratory, causal closed-loop replay of anticipatory decisions.

Protocol (registered before any evaluation run): reports/CONTINUUM_V2_E1_PROTOCOL.md.

A discrete-event simulation of the three service sites (FIFO, one slot) with EXOGENOUS background
traffic (calm/bursty regimes, CPU process), periodic telemetry (interval T, loss, last 8 reports)
and our own request stream, which joins the queues (decisions change the future state).  Every
decider sees only what the controller has received up to the instant it starts deciding; the
Oracle alone reads the true site state.  Because the sites are FIFO with sizes fixed at arrival,
the completion time of a request dispatched to a site is computable exactly from the present
state plus the (exogenous) background arrivals that reach the site before it: the Oracle is
therefore an exact clairvoyant one-step Oracle, not an estimate.

LLM deciders call a LOCAL model (Ollama) for real; the measured wall time of each call advances the
simulated clock (decision latency is never invented).  No data leaves the machine.

Usage
  python3 experiments/continuum_v2/e1_sim.py train            # selects the best immediate heuristic (seed 101)
  python3 experiments/continuum_v2/e1_sim.py run --session E1-S20261222 [--policies ...] [--seeds ...]
  python3 experiments/continuum_v2/e1_sim.py run --mock ...    # offline check, LLM = mock chooser
"""
import argparse
import bisect
import hashlib
import heapq
import itertools
import json
import math
import os
import random
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
from freshbind.continuum import snapshot as S  # noqa: E402
from freshbind.continuum import strategies as ST  # noqa: E402

# ------------------------------------------------------------------ frozen design constants (protocol §3)
SITES = ("mist", "fog", "cloud")
KLASS, DEADLINE_MS, W = "medium", 500.0, S.PENALTY_W
T_REPORT, LOSS, REPORT_DELAY_S, HIST = 1.0, 0.05, 0.002, 8
REQ_RATE, WARMUP_S, DURATION_S = 1.0, 30.0, 300.0
SEEDS_TRAIN, SEEDS_EVAL = (101,), (201, 202, 203)
CLOUD_RTT = {101: 90.0, 201: 60.0, 202: 90.0, 203: 120.0}   # calibrated on the TRAINING seed only (protocol §3)
BG = {   # background jobs/s (calm, bursty); mean job size = medium idle service time of the site
    "mist": (2.5, 8.5), "fog": (0.8, 2.8), "cloud": (15.0, 75.0)}
DWELL_S = (20.0, 8.0)                       # mean regime dwell (calm, bursty)
CPU_MEAN, CPU_SD, CPU_TAU = (35.0, 75.0), 8.0, 5.0
SIZE_SIGMA = 0.10                           # our request: lognormal factor on the idle service time
# anticipation rules (fixed a priori, protocol §4)
TTL_REFRESH_S, TTL_VALID_S = 1.0, 2.0
CTX_MAX_AGE_S, CTX_DQ = 5.0, 2
UNC_MIN_S, UNC_MAX_S = 0.25, 5.0
LLM_MODEL, LLM_INFO = "qwen3.6:35b", "uncertainty"
ORACLE_DELAYS_MS = (0, 5, 10, 20, 50, 100, 200, 350, 500)


def svc_factor(name, cpu):
    return 1.0 + S.SITE_PROFILES[name]["load_k"] * max(0.0, cpu - 60.0) / 40.0


# ------------------------------------------------------------------ exogenous world (pre-generated per seed)
class World(object):
    def __init__(self, seed):
        self.seed = seed
        rnd = random.Random("e1-world-%d" % seed)
        self.end = WARMUP_S + DURATION_S + 30.0
        self.rtt = {n: (CLOUD_RTT[seed] if n == "cloud" else S.SITE_PROFILES[n]["rtt_ms"]) for n in SITES}
        self.dt = 0.1
        self.cpu, self.regime, self.bg = {}, {}, {}
        for n in SITES:
            r = random.Random("e1-world-%d-%s" % (seed, n))
            reg, switch, cpu = 0, r.expovariate(1.0 / DWELL_S[0]), r.uniform(25, 45)
            cpus, regs, t = [], [], 0.0
            a = math.exp(-self.dt / CPU_TAU)
            while t < self.end:
                if t >= switch:
                    reg = 1 - reg
                    switch = t + r.expovariate(1.0 / DWELL_S[reg])
                cpu = CPU_MEAN[reg] + a * (cpu - CPU_MEAN[reg]) + CPU_SD * math.sqrt(1 - a * a) * r.gauss(0, 1)
                cpus.append(min(99.0, max(1.0, cpu)))
                regs.append(reg)
                t += self.dt
            self.cpu[n], self.regime[n] = cpus, regs
            arr, t = [], 0.0
            while True:     # thinning on the regime-modulated rate
                t += r.expovariate(BG[n][1])
                if t >= self.end:
                    break
                if r.random() < BG[n][self.reg_at(n, t)] / BG[n][1]:
                    size = r.expovariate(1.0 / S.SITE_PROFILES[n]["svc"][KLASS]) * svc_factor(n, self.cpu_at(n, t))
                    arr.append((t, size / 1e3))
            self.bg[n] = arr
        r = random.Random("e1-requests-%d" % seed)
        self.requests, t = [], WARMUP_S
        while True:
            t += r.expovariate(REQ_RATE)
            if t >= WARMUP_S + DURATION_S:
                break
            self.requests.append((t, r.lognormvariate(0.0, SIZE_SIGMA)))
        r = random.Random("e1-telemetry-%d" % seed)
        self.reports = {}
        for n in SITES:
            ph, out, k = r.uniform(0, T_REPORT), [], 0
            while ph + k * T_REPORT < self.end:
                ts = ph + k * T_REPORT
                out.append((ts, r.random() < LOSS, r.gauss(0, 2.0)))
                k += 1
            self.reports[n] = out

    def cpu_at(self, n, t):
        return self.cpu[n][min(len(self.cpu[n]) - 1, int(t / self.dt))]

    def reg_at(self, n, t):
        return self.regime[n][min(len(self.regime[n]) - 1, int(t / self.dt))]

    def our_size_s(self, n, t, factor):
        return S.SITE_PROFILES[n]["svc"][KLASS] * svc_factor(n, self.cpu_at(n, t)) * factor / 1e3


class Site(object):
    """FIFO single-slot server; sizes fixed at arrival; lazily processed in arrival order."""

    def __init__(self, name, bg):
        self.name, self.bg, self.bi = name, bg, 0
        self.pending, self.seq = [], itertools.count()
        self.free_at, self.comps, self.done = 0.0, [], {}

    def _next(self):
        b = self.bg[self.bi] if self.bi < len(self.bg) else None
        p = self.pending[0] if self.pending else None
        if b is None and p is None:
            return None
        if p is None or (b is not None and b[0] <= p[0]):
            return ("bg", b)
        return ("our", p)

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
                a, _, size, rid = heapq.heappop(self.pending)
            self.free_at = max(a, self.free_at) + size
            self.comps.append(self.free_at)
            if rid is not None:
                self.done[rid] = self.free_at

    def queue_len(self, t):
        self.advance(t)
        return len(self.comps) - bisect.bisect_right(self.comps, t)

    def counterfactual(self, now, arrive, size):
        """Completion of a job of `size` arriving at `arrive` (>= now), given everything known to the
        world at `now`: processed state, already-dispatched jobs, exogenous background."""
        self.advance(now)
        f, bi = self.free_at, self.bi
        pend = sorted(self.pending)
        k = 0
        while True:
            b = self.bg[bi] if bi < len(self.bg) else None
            p = pend[k] if k < len(pend) else None
            cand = [x for x in (b, p) if x is not None and x[0] < arrive]
            if not cand:
                break
            if b is not None and b[0] < arrive and (p is None or b[0] <= p[0]):
                f = max(b[0], f) + b[1]
                bi += 1
            else:
                f = max(p[0], f) + p[2]
                k += 1
        return max(arrive, f) + size

    def dispatch(self, arrive, size, rid):
        heapq.heappush(self.pending, (arrive, next(self.seq), size, rid))


def J_of(e2e_ms):
    return e2e_ms + W * max(0.0, e2e_ms - DEADLINE_MS)


# ------------------------------------------------------------------ the controller's causal view
class Telemetry(object):
    def __init__(self):
        self.hist = {n: [] for n in SITES}        # delivered reports: (t_send, cpu, queue)
        self.version = 0

    def deliver(self, n, rec):
        self.hist[n].append(rec)
        del self.hist[n][:-HIST]
        self.version += 1


PERMS = list(itertools.permutations(S.LABELS))


def build_snapshot(world, tel, t, k):
    """Snapshot in the format of freshbind/continuum/snapshot.py, from reports received up to t only."""
    sites = []
    for n in SITES:
        h = tel.hist[n]
        if not h:
            return None
        h = [h[0]] * (HIST - len(h)) + h
        last = h[-1]
        sites.append(dict(site=n, svc_idle_ms=dict(S.SITE_PROFILES[n]["svc"]), rtt_ms=world.rtt[n], slots=1,
                          load_k=S.SITE_PROFILES[n]["load_k"], interval_s=T_REPORT, age_s=round(t - last[0], 3),
                          last_cpu=round(last[1], 1), queue=int(last[2]), hist_cpu=[round(x[1], 1) for x in h],
                          hist_queue=[int(x[2]) for x in h], hist_age_s=[round(t - x[0], 3) for x in h]))
    for s, lab in zip(sites, PERMS[k % len(PERMS)]):
        s["label"] = lab
    sites.sort(key=lambda s: s["label"])
    return dict(id="e1-%d" % k, klass=KLASS, deadline_ms=DEADLINE_MS, sites=sites)


def site_of(snap, label):
    return next(s["site"] for s in snap["sites"] if s["label"] == label)


# ------------------------------------------------------------------ deciders
class LLMDecider(object):
    def __init__(self, mock=False, log=None):
        self.mock, self.log, self.calls = mock, log, 0
        if not mock:
            from freshbind.continuum.deciders import OllamaBackend
            self.be = OllamaBackend(LLM_MODEL, timeout_s=20.0)
        self.rng = random.Random("e1-mock")

    def decide(self, snap):
        hints = ST.uncertainty_hints(snap)
        prompt = S.render(snap, LLM_INFO, hints)
        self.calls += 1
        if self.mock:         # offline plumbing check: pred_unc choice, latency ~ bench p50
            lab = ST.pred_unc(snap)[0]
            res = dict(label=lab, reason="ok", wall_ms=self.rng.lognormvariate(math.log(350), 0.15))
        else:
            res = self.be.decide(prompt)
        rec = dict(label=res.get("label"), reason=res.get("reason"), wall_ms=res.get("wall_ms"),
                   prompt_sha=hashlib.sha256(prompt.encode()).hexdigest()[:16],
                   prompt_tokens=res.get("prompt_tokens"), output_tokens=res.get("output_tokens"))
        if self.log is not None:
            self.log.append(rec)
        return rec


def heuristic_label(name, snap):
    return ST.HEURISTICS[name](snap)[0]


# ------------------------------------------------------------------ simulation
class Sim(object):
    """One (policy, seed) run.  Policy kinds:
      heur            best immediate heuristic, zero latency
      oracle          instantaneous Oracle
      oracle_delay    Oracle applied after a fixed latency d (or after the per-request latencies of a sync run)
      llm_sync        LLM per request, blocking, one LLM server (FIFO)
      ant             anticipated decision cache; trigger in {ttl, ctx, unc}; decider in {llm, oracle, heur}
    """

    def __init__(self, world, policy, heur, llm=None, latency_trace=None, dispatch_trace=None, fixed_delay_ms=0.0):
        self.w, self.p, self.heur, self.llm = world, policy, heur, llm
        self.sites = {n: Site(n, world.bg[n]) for n in SITES}
        self.tel = Telemetry()
        self.ev, self.seq, self.k = [], itertools.count(), 0
        self.recs, self.calls = [], []
        self.latency_trace = list(latency_trace or [])
        self.dispatch_trace = dispatch_trace
        self.fixed_delay = fixed_delay_ms / 1e3
        self.llm_busy_until = 0.0
        self.cache = None          # dict(site, t_ctx, t_avail, valid_until, ctx, src)
        self.inflight = None
        self.pending_refresh = False
        self.queue_sync = []
        self.o_arrival = {}

    def push(self, t, kind, payload=None):
        heapq.heappush(self.ev, (t, next(self.seq), kind, payload))

    def snapshot(self, t):
        self.k += 1
        return build_snapshot(self.w, self.tel, t, self.k)

    # ---- oracle
    def oracle_site(self, t, factor):
        best, bestJ = None, None
        for n in SITES:
            e2e = self.e2e_if(n, t, factor, t)
            jj = J_of(e2e)
            if bestJ is None or jj < bestJ:
                best, bestJ = n, jj
        return best, bestJ

    def e2e_if(self, n, t_dispatch, factor, t_req):
        """End-to-end (ms) of a request that arrived at t_req and is dispatched to n at t_dispatch."""
        half = self.w.rtt[n] / 2e3
        size = self.w.our_size_s(n, t_dispatch + half, factor)
        comp = self.sites[n].counterfactual(t_dispatch, t_dispatch + half, size)
        return (comp + half - t_req) * 1e3

    # ---- dispatch
    def dispatch(self, t, rid, t_req, factor, n, src, t_ctx=None, extra=None):
        half = self.w.rtt[n] / 2e3
        o_site, o_J = self.o_arrival[rid]          # computed at the request's arrival instant
        o_site_now, _ = self.oracle_site(t, factor)
        # phi(X_t): Oracle value of the state found at dispatch, measured FROM dispatch (theory: Gamma, Delta)
        phi_dispatch = min(J_of(self.e2e_if(m, t, factor, t)) for m in SITES)
        pred_e2e = self.e2e_if(n, t, factor, t_req)
        size = self.w.our_size_s(n, t + half, factor)
        self.sites[n].dispatch(t + half, size, rid)
        rec = dict(rid=rid, t_req=t_req, t_dispatch=t, site=n, src=src, decision_ms=(t - t_req) * 1e3,
                   phi_dispatch=phi_dispatch,
                   age_at_use_s=None if t_ctx is None else t - t_ctx, oracle_inst_site=o_site, oracle_inst_J=o_J,
                   oracle_at_dispatch_site=o_site_now, e2e_pred_ms=pred_e2e, factor=factor)
        if extra:
            rec.update(extra)
        self.recs.append(rec)

    # ---- anticipation helpers
    def ant_decide(self, t_ctx, snap):
        """Returns (site, wall_s, call record or None) for the cache decider."""
        dec = self.p["decider"]
        if dec == "llm":
            r = self.llm.decide(snap)
            r["t_ctx"] = t_ctx
            self.calls.append(r)
            site = site_of(snap, r["label"]) if r["label"] else None
            return site, r["wall_ms"] / 1e3, r
        wall = self.latency_trace.pop(0) / 1e3 if self.latency_trace else 0.0
        if dec == "oracle":
            return self.oracle_site(t_ctx, 1.0)[0], wall, None
        return site_of(snap, heuristic_label(self.heur, snap)), wall, None

    def unc_horizon(self, snap):
        hints = ST.uncertainty_hints(snap)
        order = sorted(hints, key=lambda lab: hints[lab]["J"])
        margin = hints[order[1]]["J"] - hints[order[0]]["J"]
        rate = 0.0
        for lab in order[:2]:
            s = next(x for x in snap["sites"] if x["label"] == lab)
            h = s["hist_queue"]
            d1 = sum(abs(b - a) for a, b in zip(h[:-1], h[1:])) / max(1, len(h) - 1)
            rate += S.service_ms(s["svc_idle_ms"], KLASS, s["last_cpu"], s["load_k"]) * d1 / s["interval_s"]
        H = UNC_MAX_S if rate <= 0 else margin / rate
        return min(UNC_MAX_S, max(UNC_MIN_S, H))

    def ctx_key(self, snap):
        return dict(heur=site_of(snap, heuristic_label(self.heur, snap)),
                    q={s["site"]: s["queue"] for s in snap["sites"]})

    def ctx_changed(self, a, b):
        return a["heur"] != b["heur"] or any(abs(a["q"][n] - b["q"][n]) >= CTX_DQ for n in SITES)

    def start_refresh(self, t):
        if self.inflight is not None:
            self.pending_refresh = True
            return
        snap = self.snapshot(t)
        if snap is None:
            return
        site, wall, rec = self.ant_decide(t, snap)
        self.inflight = dict(t_ctx=t, site=site, ctx=self.ctx_key(snap), snap=snap,
                             H=self.unc_horizon(snap) if self.p["trigger"] == "unc" else None)
        self.push(t + wall, "ant_done")

    def cache_valid(self, t):
        c = self.cache
        if c is None or c["site"] is None:
            return False
        trig = self.p["trigger"]
        if trig == "ttl":
            return t - c["t_ctx"] <= TTL_VALID_S
        if trig == "ctx":
            return not c.get("invalid") and t - c["t_ctx"] <= CTX_MAX_AGE_S
        return t <= c["valid_until"]

    # ---- main loop
    def run(self):
        w = self.w
        for n in SITES:
            for ts, lost, noise in w.reports[n]:
                if not lost:
                    self.push(ts, "report", (n, noise))
        for i, (t, f) in enumerate(w.requests):
            self.push(t, "req", (i, f))
        kind = self.p["kind"]
        if kind == "ant":
            self.push(WARMUP_S - 10.0, "ant_tick")
        while self.ev:
            t, _, ev, pl = heapq.heappop(self.ev)
            if t > w.end:
                break
            if ev == "report":
                n, noise = pl
                q = self.sites[n].queue_len(t)
                cpu = min(99.0, max(1.0, w.cpu_at(n, t) + noise))
                self.push(t + REPORT_DELAY_S, "deliver", (n, (t, cpu, q)))
            elif ev == "deliver":
                self.tel.deliver(pl[0], pl[1])
                if kind == "ant" and self.p["trigger"] == "ctx" and t >= WARMUP_S - 10.0:
                    snap = build_snapshot(w, self.tel, t, 0)
                    if snap is not None:
                        key = self.ctx_key(snap)
                        if self.cache is not None and not self.cache.get("invalid") and \
                                self.ctx_changed(self.cache["ctx"], key):
                            self.cache["invalid"] = True
                            self.cache["invalid_at"] = t
                            self.start_refresh(t)
            elif ev == "req":
                self.on_request(t, *pl)
            elif ev == "sync_start":
                self.sync_start(t)
            elif ev == "sync_done":
                i, t_req, f, snap, r = pl
                self.llm_busy_until = t
                if r["label"]:
                    self.dispatch(t, i, t_req, f, site_of(snap, r["label"]), "llm_sync")
                else:
                    self.dispatch(t, i, t_req, f, site_of(snap, heuristic_label(self.heur, snap)), "fallback_invalid")
                if self.queue_sync:
                    self.push(t, "sync_start")
            elif ev == "delayed":
                i, t_req, f = pl
                self.dispatch(t, i, t_req, f, self.oracle_site(t, f)[0], "oracle_delay")
            elif ev == "ant_tick":
                trig = self.p["trigger"]
                if trig == "ttl":
                    self.start_refresh(t)
                elif self.cache is None and self.inflight is None:
                    self.start_refresh(t)
            elif ev == "ant_done":
                inf, self.inflight = self.inflight, None
                trig = self.p["trigger"]
                c = dict(site=inf["site"], t_ctx=inf["t_ctx"], t_avail=t, ctx=inf["ctx"])
                if trig == "unc":
                    c["valid_until"] = inf["t_ctx"] + inf["H"]
                    c["H"] = inf["H"]
                if trig == "ctx":   # a change observed while deciding invalidates on arrival
                    snap = build_snapshot(w, self.tel, t, 0)
                    if snap is not None and self.ctx_changed(inf["ctx"], self.ctx_key(snap)):
                        c["invalid"], c["invalid_at"] = True, t
                        self.pending_refresh = True
                if inf["site"] is not None:
                    self.cache = c
                elif trig == "ctx":         # invalid LLM answer: retry at once
                    self.pending_refresh = True
                if trig == "ttl":
                    self.push(max(t, inf["t_ctx"] + TTL_REFRESH_S), "ant_tick")
                elif trig == "unc":
                    self.push(max(t, c.get("valid_until", t)), "ant_refresh")
                if self.pending_refresh:
                    self.pending_refresh = False
                    self.start_refresh(t)
                elif trig == "ctx":
                    self.push(inf["t_ctx"] + CTX_MAX_AGE_S, "ant_refresh_age", inf["t_ctx"])
            elif ev == "ant_refresh":
                self.start_refresh(t)
            elif ev == "ant_refresh_age":
                if self.cache is not None and self.cache["t_ctx"] == pl and self.inflight is None:
                    self.start_refresh(t)
        for s in self.sites.values():
            s.advance(float("inf"))
        for r in self.recs:
            n = r["site"]
            comp = self.sites[n].done[r["rid"]]
            e2e = (comp + w.rtt[n] / 2e3 - r["t_req"]) * 1e3
            r.update(e2e_ms=e2e, J=J_of(e2e), miss=e2e > DEADLINE_MS)
        return self.recs

    def on_request(self, t, i, f):
        self.o_arrival[i] = self.oracle_site(t, f)
        kind = self.p["kind"]
        if kind == "oracle":
            self.dispatch(t, i, t, f, self.oracle_site(t, f)[0], "oracle")
        elif kind == "heur":
            snap = self.snapshot(t)
            self.dispatch(t, i, t, f, site_of(snap, heuristic_label(self.heur, snap)), "heur")
        elif kind == "oracle_delay":
            d = self.dispatch_trace[i] - t if self.dispatch_trace is not None else self.fixed_delay
            self.push(t + d, "delayed", (i, t, f))
        elif kind == "llm_sync":
            self.queue_sync.append((i, t, f))
            if self.llm_busy_until <= t and len(self.queue_sync) == 1:
                self.push(t, "sync_start")
        elif kind == "ant":
            if self.cache_valid(t):
                c = self.cache
                self.dispatch(t, i, t, f, c["site"], "cache_" + self.p["decider"], t_ctx=c["t_ctx"],
                              extra=dict(t_avail=c["t_avail"]))
            else:
                snap = self.snapshot(t)
                self.dispatch(t, i, t, f, site_of(snap, heuristic_label(self.heur, snap)), "fallback_heur")

    def sync_start(self, t):
        if not self.queue_sync or self.llm_busy_until > t:
            return
        i, t_req, f = self.queue_sync.pop(0)
        snap = self.snapshot(t)
        r = self.llm.decide(snap)
        r["t_ctx"] = t
        self.calls.append(r)
        self.llm_busy_until = t + r["wall_ms"] / 1e3
        self.push(self.llm_busy_until, "sync_done", (i, t_req, f, snap, r))


POLICIES = {
    "H_imm": dict(kind="heur"),
    "O_inst": dict(kind="oracle"),
    "LLM_sync": dict(kind="llm_sync"),
    "O_sync_lat": dict(kind="oracle_delay", from_="LLM_sync"),
    "A_LLM_ttl": dict(kind="ant", trigger="ttl", decider="llm"),
    "A_LLM_ctx": dict(kind="ant", trigger="ctx", decider="llm"),
    "A_LLM_unc": dict(kind="ant", trigger="unc", decider="llm"),
    "A_O_ttl": dict(kind="ant", trigger="ttl", decider="oracle", lat_from="A_LLM_ttl"),
    "A_O_ctx": dict(kind="ant", trigger="ctx", decider="oracle", lat_from="A_LLM_ctx"),
    "A_O_unc": dict(kind="ant", trigger="unc", decider="oracle", lat_from="A_LLM_unc"),
    "A_H_ttl": dict(kind="ant", trigger="ttl", decider="heur", lat_from="A_LLM_ttl"),
}
ORDER = ["H_imm", "O_inst", "LLM_sync", "O_sync_lat", "A_LLM_ttl", "A_LLM_ctx", "A_LLM_unc",
         "A_O_ttl", "A_O_ctx", "A_O_unc", "A_H_ttl"]


def train():
    """Selects the best immediate heuristic on the TRAINING seed only (no LLM involved)."""
    out = {}
    for seed in SEEDS_TRAIN:
        w = World(seed)
        for h in ("last_value", "ewma", "aoi_aware", "prediction", "unc_te_a", "unc_te_b", "pred_unc"):
            recs = Sim(w, dict(kind="heur"), h).run()
            out.setdefault(h, []).extend(r["J"] for r in recs)
        o = Sim(w, dict(kind="oracle"), "pred_unc").run()
        out.setdefault("oracle", []).extend(r["J"] for r in o)
    means = {k: sum(v) / len(v) for k, v in out.items()}
    best = min((k for k in means if k != "oracle"), key=means.get)
    res = dict(seeds=SEEDS_TRAIN, mean_J=means, best_immediate=best, n=len(out["oracle"]))
    path = os.path.join(ROOT, "configs/continuum_v2/e1_train.json")
    with open(path, "w") as f:
        json.dump(res, f, indent=1, sort_keys=True)
    print(json.dumps(res, indent=1, sort_keys=True))
    return res


def run(a):
    with open(os.path.join(ROOT, "configs/continuum_v2/e1_train.json")) as f:
        heur = json.load(f)["best_immediate"]
    out = os.path.join(ROOT, "data/continuum_v2/e1", a.session + ("-mock" if a.mock else ""))
    os.makedirs(out, exist_ok=True)
    if not a.mock:
        from experiments.continuum_v2.bench_local_llm import gate, gpu_card
        url = os.environ.get("FRESHBIND_OLLAMA_URL") or json.load(open(os.path.join(
            ROOT, "configs/testbed/inventory.json")))["ollama_url"]
        os.environ["FRESHBIND_OLLAMA_URL"] = url
    meta = dict(session=a.session, mock=a.mock, heur=heur, model=LLM_MODEL, info=LLM_INFO, started=time.time(),
                constants=dict(T_REPORT=T_REPORT, LOSS=LOSS, REQ_RATE=REQ_RATE, DURATION_S=DURATION_S,
                               TTL_REFRESH_S=TTL_REFRESH_S, TTL_VALID_S=TTL_VALID_S, CTX_DQ=CTX_DQ,
                               CTX_MAX_AGE_S=CTX_MAX_AGE_S, UNC=(UNC_MIN_S, UNC_MAX_S), BG=BG, DWELL_S=DWELL_S,
                               CLOUD_RTT=CLOUD_RTT, ORACLE_DELAYS_MS=ORACLE_DELAYS_MS),
                code_sha=hashlib.sha256(open(__file__, "rb").read()).hexdigest())
    with open(os.path.join(out, "meta.json"), "w") as f:
        json.dump(meta, f, indent=1, sort_keys=True)
    seeds = [int(s) for s in a.seeds.split(",")] if a.seeds else list(SEEDS_EVAL)
    pols = a.policies.split(",") if a.policies else ORDER
    for seed in seeds:
        w = World(seed)
        done = {}
        for name in pols + ["O_d%d" % d for d in ORACLE_DELAYS_MS]:
            path = os.path.join(out, "%s-seed%d.json" % (name, seed))
            if os.path.exists(path):
                with open(path) as f:
                    done[name] = json.load(f)
                continue
            if name.startswith("O_d"):
                p, kw = dict(kind="oracle_delay"), dict(fixed_delay_ms=float(name[3:]))
            else:
                p, kw = dict(POLICIES[name]), {}
            llm = None
            if p.get("decider") == "llm" or p["kind"] == "llm_sync":
                if not a.mock:
                    gate(url, gpu_card(), [LLM_MODEL])
                llm = LLMDecider(mock=a.mock)
                if not a.mock:      # discarded warm-up calls (model load), as in the bench
                    for _ in range(3):
                        llm.decide(build_snapshot_dummy(w))
                    llm.calls = 0
            if "from_" in p:
                src = done[p["from_"]]["records"]
                kw["dispatch_trace"] = {r["rid"]: r["t_dispatch"] for r in src}
            if "lat_from" in p:
                kw["latency_trace"] = [c["wall_ms"] for c in done[p["lat_from"]]["calls"]]
            t0 = time.time()
            sim = Sim(w, p, heur, llm=llm, **kw)
            recs = sim.run()
            res = dict(policy=name, seed=seed, spec=p, records=recs, calls=sim.calls, wall_s=time.time() - t0)
            with open(path, "w") as f:
                json.dump(res, f)
            done[name] = res
            mj = sum(r["J"] for r in recs) / len(recs)
            print("seed %d %-11s n=%d J=%.1f calls=%d (%.0f s)" % (seed, name, len(recs), mj, len(sim.calls),
                                                                     time.time() - t0), flush=True)


def build_snapshot_dummy(w):
    tel = Telemetry()
    for n in SITES:
        for k in range(HIST):
            tel.deliver(n, (k * T_REPORT, 40.0, 1))
    return build_snapshot(w, tel, HIST * T_REPORT, 0)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("train")
    r = sub.add_parser("run")
    r.add_argument("--session", required=True)
    r.add_argument("--mock", action="store_true")
    r.add_argument("--seeds", default="")
    r.add_argument("--policies", default="")
    a = ap.parse_args()
    if a.cmd == "train":
        train()
    else:
        run(a)


if __name__ == "__main__":
    main()
