"""E2 - offline exploratory study: when can an ANTICIPATED decision beat an IMMEDIATE heuristic?

Protocol: reports/CONTINUUM_V2_E2_PROTOCOL.md (registered before evaluation).  No paid API, no LLM, no devices.
E1 code is imported read-only (Site, J helpers); nothing in e1_sim.py is changed.

Three evaluation modes on the same parameterised causal world (FIFO sites, exogenous background with regimes,
periodic lossy telemetry, our own Poisson requests):
  OL  open loop: one reference trajectory routed by the scenario's best immediate heuristic; every rule x age
      is evaluated per request by the EXACT one-step counterfactual (no feedback on the queues).
  CL  closed loop, fixed age: each (rule, age) routes its own requests; a request at t uses the rule's
      decision computed from the information available at t - age (no reuse).
  AU  autonomous anticipation: decision cache with decider latency L and an invalidation policy
      (ttl / ctx / unc); FS = the realised schedule of the EWMA decider imposed on the other deciders.
Rules (operational, causal): LV, EWMA, BEST (dev-selected), PQ (AR(1) queue predictor, projected to the use
instant), PQ0 (same, not projected), PC (completion predictor = PQ model + online residual correction from
observed own completions), CONST (dev-selected constant site).
References (privileged, never operational): STALE (exact winner at the context instant), BAYES (Monte-Carlo
minimiser of the expected cost at the use instant given the TRUE state at the context instant), O_INST
(clairvoyant one-step Oracle at the use instant; CLAIR in the protocol).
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
from experiments.continuum_v2.e1_sim import Site  # noqa: E402  (read-only reuse)

SITES = ("mist", "fog", "cloud")
LABEL = {"mist": "A", "fog": "B", "cloud": "C"}
SITE_OF = {v: k for k, v in LABEL.items()}
W = S.PENALTY_W
WARMUP_S, DURATION_S, TAIL_S = 30.0, 300.0, 20.0
LOSS, REPORT_DELAY_S, HIST = 0.05, 0.002, 8
AGES = (0.0, 0.1, 0.25, 0.5, 1.0, 2.0)
BAYES_AGES = (0.0, 0.25, 1.0)
BAYES_K = 16
HEURS = ("last_value", "ewma", "aoi_aware", "prediction", "unc_te_a", "unc_te_b", "pred_unc")
MEAN_HIGH = {"mist": 2.5 * 1.686, "fog": 0.8 * 1.686, "cloud": 15.0 * 1.686}     # = E1 mean rates
VAR = {"V1": dict(ratio=1.5, dwell=(20.0, 8.0)), "V2": dict(ratio=4.0, dwell=(4.0, 1.6))}
CPU_MEAN, CPU_SD, CPU_TAU = (35.0, 75.0), 8.0, 5.0
SIZE_SIGMA = 0.10
CTX_MAX_AGE_S, CTX_DQ = 5.3, 2          # 5.3: never a multiple of the report intervals (E1 tie artefact)
UNC_MIN_S, UNC_MAX_S = 0.25, 5.3
PQ_MU_ALPHA, PC_ALPHA = 0.02, 0.2

# fractional factorial 2^(4-1), I = ABCD  (A load, B variability, C report interval, D demand), x 3 RTT
LEVELS = dict(load=("low", "high"), var=("V1", "V2"), T=(0.25, 1.0), demand=("low", "medium"))
RTTS = (60.0, 90.0, 120.0)


def cells():
    out = []
    for a, b, c in itertools.product((-1, 1), repeat=3):
        d = a * b * c
        base = dict(load=LEVELS["load"][a > 0], var=LEVELS["var"][b > 0], T=LEVELS["T"][c > 0],
                    demand=LEVELS["demand"][d > 0])
        for r in RTTS:
            out.append(dict(base, rtt=r))
    return out


def cell_id(c):
    return "%s-%s-T%g-%s-rtt%d" % (c["load"], c["var"], c["T"], c["demand"], c["rtt"])


def J_of(e2e_ms, deadline):
    return e2e_ms + W * max(0.0, e2e_ms - deadline)


def svc_factor(name, cpu):
    return 1.0 + S.SITE_PROFILES[name]["load_k"] * max(0.0, cpu - 60.0) / 40.0


# ------------------------------------------------------------------ exogenous world
class World(object):
    def __init__(self, seed, cell):
        self.seed, self.cell = seed, cell
        self.klass = cell["demand"]
        self.deadline = float(S.DEADLINE_MS[self.klass])
        self.T = cell["T"]
        self.end = WARMUP_S + DURATION_S + TAIL_S
        self.rtt = {n: (cell["rtt"] if n == "cloud" else S.SITE_PROFILES[n]["rtt_ms"]) for n in SITES}
        v = VAR[cell["var"]]
        mult = 1.0 if cell["load"] == "high" else 0.6
        self.dt = 0.1
        self.cpu, self.regime, self.bg, self.rates = {}, {}, {}, {}
        for n in SITES:
            # world randomness depends on (seed, site, var) only: RTT, T and demand share it (common random numbers)
            r = random.Random("e2-world-%d-%s-%s" % (seed, n, cell["var"]))
            mean = MEAN_HIGH[n] * mult
            dc, db = v["dwell"]
            lc = mean * (dc + db) / (dc + v["ratio"] * db)
            self.rates[n] = (lc, v["ratio"] * lc)
            reg, switch, cpu = 0, r.expovariate(1.0 / dc), r.uniform(25, 45)
            cpus, regs, t = [], [], 0.0
            a = math.exp(-self.dt / CPU_TAU)
            while t < self.end + 5:
                if t >= switch:
                    reg = 1 - reg
                    switch = t + r.expovariate(1.0 / v["dwell"][reg])
                cpu = CPU_MEAN[reg] + a * (cpu - CPU_MEAN[reg]) + CPU_SD * math.sqrt(1 - a * a) * r.gauss(0, 1)
                cpus.append(min(99.0, max(1.0, cpu)))
                regs.append(reg)
                t += self.dt
            self.cpu[n], self.regime[n] = cpus, regs
            arr, t, top = [], 0.0, self.rates[n][1]
            ru = random.Random("e2-arr-%d-%s-%s-%s" % (seed, n, cell["var"], cell["load"]))
            while True:
                t += ru.expovariate(top)
                if t >= self.end:
                    break
                if ru.random() < self.rates[n][self.reg_at(n, t)] / top:
                    size = ru.expovariate(1.0 / S.SITE_PROFILES[n]["svc"]["medium"]) * svc_factor(n, self.cpu_at(n, t))
                    arr.append((t, size / 1e3))
            self.bg[n] = arr
        rate = 1.0 if cell["load"] == "low" else 2.0
        rq = random.Random("e2-req-%d-%s" % (seed, cell["load"]))
        self.requests, t = [], WARMUP_S
        while True:
            t += rq.expovariate(rate)
            if t >= WARMUP_S + DURATION_S:
                break
            self.requests.append((t, rq.lognormvariate(0.0, SIZE_SIGMA)))
        rt = random.Random("e2-tel-%d-%g" % (seed, self.T))
        self.reports = {}
        for n in SITES:
            ph, out, k = rt.uniform(0, self.T), [], 0
            while ph + k * self.T < self.end:
                out.append((ph + k * self.T, rt.random() < LOSS, rt.gauss(0, 2.0)))
                k += 1
            self.reports[n] = out

    def cpu_at(self, n, t):
        return self.cpu[n][min(len(self.cpu[n]) - 1, int(t / self.dt))]

    def reg_at(self, n, t):
        return self.regime[n][min(len(self.regime[n]) - 1, int(t / self.dt))]

    def size_s(self, n, t, factor):
        return S.SITE_PROFILES[n]["svc"][self.klass] * svc_factor(n, self.cpu_at(n, t)) * factor / 1e3


# ------------------------------------------------------------------ causal predictors (state per run)
class Predictors(object):
    """Causal state shared by PQ/PQ0/PC: online queue mean per site, own-completion residuals."""

    def __init__(self, world, rho):
        self.w, self.rho = world, rho
        self.mu = {n: None for n in SITES}
        self.bias = {n: 0.0 for n in SITES}
        self.outstanding = []         # (rid, site, pred_e2e_ms, t_req)
        self.audit = []               # (now, response_time) of every consumed residual (causality test)
        self.consumed_until = 0.0

    def on_report(self, n, q):
        m = self.mu[n]
        self.mu[n] = float(q) if m is None else (1 - PQ_MU_ALPHA) * m + PQ_MU_ALPHA * q

    def q_hat(self, s, horizon_s):
        n = s["site"]
        mu = self.mu[n] if self.mu[n] is not None else s["queue"]
        rho = self.rho.get(n, 0.9)
        return max(0.0, mu + (rho ** (horizon_s / s["interval_s"])) * (s["queue"] - mu))

    def model_J(self, snap, s, q):
        return S.objective(S.site_profile(s), snap["klass"], ST.predict_cpu(s), q, snap["deadline_ms"])

    def model_e2e(self, snap, s, q):
        return S.completion_ms(S.site_profile(s), snap["klass"], ST.predict_cpu(s), q)

    def learn(self, sites, now):
        """Consume residuals of own requests whose RESPONSE has arrived by `now` (causal)."""
        keep = []
        for st in sites.values():
            st.advance(now)
        for rid, n, pred, t_req in self.outstanding:
            st = sites[n]
            if rid in st.done and st.done[rid] + self.w.rtt[n] / 2e3 <= now:
                actual = (st.done[rid] + self.w.rtt[n] / 2e3 - t_req) * 1e3
                self.audit.append((now, st.done[rid] + self.w.rtt[n] / 2e3))
                self.bias[n] = (1 - PC_ALPHA) * self.bias[n] + PC_ALPHA * (actual - pred)
            else:
                keep.append((rid, n, pred, t_req))
        self.outstanding = keep

    def choose(self, kind, snap, extra_age):
        best, bv = None, None
        for s in snap["sites"]:
            h = s["age_s"] + (extra_age if kind != "PQ0" else 0.0)
            q = self.q_hat(s, h)
            if kind == "PC":
                e2e = self.model_e2e(snap, s, q) + self.bias[s["site"]]
                v = J_of(e2e, snap["deadline_ms"])
            else:
                v = self.model_J(snap, s, q)
            if bv is None or v < bv - 1e-12:
                best, bv = s["site"], v
        return best


# ------------------------------------------------------------------ simulation
class Sim(object):
    def __init__(self, world, mode, rule, age=0.0, best=None, const=None, rho=None, bayes=False,
                 latency=0.0, inval=None, imposed=None, open_rules=None):
        self.w, self.mode, self.rule, self.age = world, mode, rule, age
        self.best, self.const = best, const
        self.sites = {n: Site(n, world.bg[n]) for n in SITES}
        self.hist = {n: [] for n in SITES}          # delivered (t_send, cpu, q, t_deliver)
        self.pred = Predictors(world, rho or {})
        self.ev, self.seq = [], itertools.count()
        self.recs, self.calls = [], []
        self.ctx_choice = {}                        # (rid, rule, age) -> site
        self.bayes = bayes
        self.latency, self.inval, self.imposed = latency, inval, imposed
        self.open_rules = open_rules or []
        self.cache, self.inflight, self.pending = None, None, False
        self.ready = {}
        self.rng = random.Random("e2-bayes-%d" % world.seed)
        self.snap_log = []                          # (t_built, max_delivery_time_used) causality audit

    def push(self, t, kind, payload=None, prio=1):
        heapq.heappush(self.ev, (t, prio, next(self.seq), kind, payload))

    # ---- information
    def snapshot(self, t):
        sites, used = [], 0.0
        for n in SITES:
            h = [x for x in self.hist[n] if x[3] <= t + 1e-12][-HIST:]
            if not h:
                return None
            used = max(used, max(x[3] for x in h))
            h = [h[0]] * (HIST - len(h)) + h
            last = h[-1]
            sites.append(dict(site=n, svc_idle_ms=dict(S.SITE_PROFILES[n]["svc"]), rtt_ms=self.w.rtt[n], slots=1,
                              load_k=S.SITE_PROFILES[n]["load_k"], interval_s=self.w.T, age_s=t - last[0],
                              last_cpu=last[1], queue=int(last[2]), hist_cpu=[x[1] for x in h],
                              hist_queue=[int(x[2]) for x in h], hist_age_s=[t - x[0] for x in h], label=LABEL[n]))
        self.snap_log.append((t, used))
        return dict(klass=self.w.klass, deadline_ms=self.w.deadline, sites=sites)

    def rule_site(self, rule, snap, t, extra_age):
        if rule == "CONST":
            return self.const
        if rule in ("PQ", "PQ0", "PC"):
            if rule == "PC":
                self.pred.learn(self.sites, t)
            return self.pred.choose(rule, snap, extra_age)
        if rule == "STALE":
            return self.oracle(t, 1.0)[0]
        if rule == "BAYES":
            return self.bayes_site(t, t + extra_age)
        name = {"LV": "last_value", "EWMA": "ewma", "BEST": self.best}.get(rule, rule)
        if name.startswith("const:"):
            return name.split(":")[1]
        return SITE_OF[ST.HEURISTICS[name](snap)[0]]

    # ---- truth
    def e2e_if(self, n, t_disp, factor, t_req):
        half = self.w.rtt[n] / 2e3
        size = self.w.size_s(n, t_disp + half, factor)
        return (self.sites[n].counterfactual(t_disp, t_disp + half, size) + half - t_req) * 1e3

    def oracle(self, t, factor):
        vals = {n: J_of(self.e2e_if(n, t, factor, t), self.w.deadline) for n in SITES}
        b = min(SITES, key=lambda n: vals[n])
        return b, vals

    def bayes_site(self, t_ctx, t_use):
        """argmin_a E[g(e2e_a) | true state at t_ctx]: Monte Carlo over the exogenous future (regime path,
        CPU, background arrivals and sizes) from t_ctx; own jobs already dispatched are known; own future
        dispatches are not modelled (documented limitation)."""
        best, bv = None, None
        for n in SITES:
            st = self.sites[n]
            st.advance(t_ctx)
            half = self.w.rtt[n] / 2e3
            arrive = t_use + half
            pend = sorted((a, s) for a, _, s, _ in st.pending)
            lam = self.w.rates[n]
            dw = VAR[self.w.cell["var"]]["dwell"]
            reg0, cpu0 = self.w.reg_at(n, t_ctx), self.w.cpu_at(n, t_ctx)
            acc = 0.0
            for _ in range(BAYES_K):
                r, t, reg, f = self.rng, t_ctx, reg0, st.free_at
                switch = t_ctx + r.expovariate(1.0 / dw[reg])
                arr = []
                while True:
                    t += r.expovariate(lam[1])
                    while t >= switch:
                        reg = 1 - reg
                        switch += r.expovariate(1.0 / dw[reg])
                    if t >= arrive:
                        break
                    if r.random() < lam[reg] / lam[1]:
                        arr.append((t, r.expovariate(1.0 / S.SITE_PROFILES[n]["svc"]["medium"]) * svc_factor(n, cpu0) / 1e3))
                for a, s in sorted(arr + pend):
                    if a >= arrive:
                        break
                    f = max(a, f) + s
                size = S.SITE_PROFILES[n]["svc"][self.w.klass] * svc_factor(n, cpu0) * r.lognormvariate(0, SIZE_SIGMA) / 1e3
                e2e = (max(arrive, f) + size + half - t_use) * 1e3
                acc += J_of(e2e, self.w.deadline)
            v = acc / BAYES_K
            if bv is None or v < bv:
                best, bv = n, v
        return best

    # ---- dispatch
    def dispatch(self, t, i, f, n, src, t_ctx=None, extra=None):
        o_site, o_vals = self.oracle(t, f)
        half = self.w.rtt[n] / 2e3
        pred = None
        snap = None
        rec = dict(rid=i, t_req=t, site=n, src=src, age=None if t_ctx is None else t - t_ctx,
                   oracle_site=o_site, oracle_J=o_vals[o_site], J_pred=o_vals[n], factor=f)
        if extra:
            rec.update(extra)
        self.sites[n].dispatch(t + half, self.w.size_s(n, t + half, f), i)
        snap = self.snapshot(t)
        if snap is not None:
            s = next(x for x in snap["sites"] if x["site"] == n)
            pred = self.pred.model_e2e(snap, s, self.pred.q_hat(s, s["age_s"]))
            self.pred.outstanding.append((i, n, pred, t))
        self.recs.append(rec)
        return o_vals

    # ---- main loop
    def run(self):
        w = self.w
        for n in SITES:
            for ts, lost, noise in w.reports[n]:
                if not lost:
                    self.push(ts, "report", (n, noise), prio=0)
        for i, (t, f) in enumerate(w.requests):
            self.push(t, "req", (i, f), prio=3)
            if self.mode == "CL" and self.age > 0:
                self.push(t - self.age, "ctx", i, prio=2)
            if self.mode == "OL":
                for (rule, age) in self.open_rules:
                    if age > 0:
                        self.push(t - age, "olctx", (i, rule, age), prio=2)
        if self.mode == "AU":
            if self.imposed is not None:
                for k, c in enumerate(self.imposed["calls"]):
                    self.push(c["t_ctx"], "imp_refresh", k, prio=2)
            else:
                self.push(WARMUP_S - 10.0, "tick", None, prio=2)
        while self.ev:
            t, _, _, ev, pl = heapq.heappop(self.ev)
            if t > w.end:
                break
            if ev == "report":
                n, noise = pl
                q = self.sites[n].queue_len(t)
                cpu = min(99.0, max(1.0, w.cpu_at(n, t) + noise))
                self.push(t + REPORT_DELAY_S, "deliver", (n, (t, cpu, q)), prio=0)
            elif ev == "deliver":
                n, (ts, cpu, q) = pl
                self.hist[n].append((ts, cpu, q, t))
                self.pred.on_report(n, q)
                if self.mode == "AU" and self.imposed is None and self.inval == "ctx":
                    self.ctx_check(t)
            elif ev == "ctx":
                snap = self.snapshot(t)
                self.ctx_choice[pl] = (self.rule_site(self.rule, snap, t, self.age) if snap else None, t)
            elif ev == "olctx":
                i, rule, age = pl
                snap = self.snapshot(t)
                self.ctx_choice[(i, rule, age)] = self.rule_site(rule, snap, t, age) if snap else None
            elif ev == "req":
                self.on_request(t, *pl)
            elif ev in ("tick", "refresh"):
                self.start_refresh(t)
            elif ev == "imp_refresh":
                self.imposed_refresh(t, pl)
            elif ev == "done":
                self.finish_refresh(t)
            elif ev == "age_check":
                if self.cache is not None and self.cache["t_ctx"] == pl and self.inflight is None:
                    self.start_refresh(t)
        for s in self.sites.values():
            s.advance(float("inf"))
        for r in self.recs:
            n = r["site"]
            e2e = (self.sites[n].done[r["rid"]] + w.rtt[n] / 2e3 - r["t_req"]) * 1e3
            r.update(e2e=e2e, J=J_of(e2e, w.deadline), miss=e2e > w.deadline)
        return self.recs

    def on_request(self, t, i, f):
        if self.mode == "OL":
            snap = self.snapshot(t)
            ref = self.rule_site("BEST", snap, t, 0.0)
            vals = self.dispatch(t, i, f, ref, "ref")
            ev = {}
            for (rule, age) in self.open_rules:
                if rule == "O_INST":
                    site = min(SITES, key=lambda n: vals[n])
                elif age == 0:
                    site = self.rule_site(rule, snap, t, 0.0)
                else:
                    site = self.ctx_choice.pop((i, rule, age), None)
                ev["%s@%g" % (rule, age)] = None if site is None else vals[site]
            self.recs[-1]["open"] = ev
            return
        if self.mode == "CL":
            if self.rule == "O_INST":
                self.dispatch(t, i, f, self.oracle(t, f)[0], "oracle")
                return
            if self.age > 0:
                site, tc = self.ctx_choice.pop(i, (None, None))
                if site is not None:
                    self.dispatch(t, i, f, site, "ctx", t_ctx=tc)
                    return
            snap = self.snapshot(t)
            self.dispatch(t, i, f, self.rule_site(self.rule, snap, t, 0.0), "imm" if self.age == 0 else "nocontext")
            return
        # AU
        if self.imposed is not None:
            src, avail = self.imposed["use"][i]
            if src == "cache":
                site, tc = self.ready[avail]
                self.dispatch(t, i, f, site, "cache", t_ctx=tc)
                return
        elif self.cache_valid(t):
            self.dispatch(t, i, f, self.cache["site"], "cache", t_ctx=self.cache["t_ctx"],
                          extra=dict(t_avail=self.cache["t_avail"]))
            return
        snap = self.snapshot(t)
        self.dispatch(t, i, f, self.rule_site("BEST", snap, t, 0.0), "fallback")

    # ---- AU machinery
    def cache_valid(self, t):
        c = self.cache
        if c is None:
            return False
        if self.inval == "ttl":
            return t - c["t_ctx"] <= 2 * self.w.T + self.latency
        if self.inval == "ctx":
            return not c.get("invalid") and t - c["t_ctx"] <= CTX_MAX_AGE_S
        return t <= c["valid_until"]

    def ctx_key(self, snap):
        h = SITE_OF[ST.HEURISTICS["ewma"](snap)[0]]
        return dict(h=h, q={s["site"]: s["queue"] for s in snap["sites"]})

    def ctx_check(self, t):
        if self.cache is None or self.cache.get("invalid"):
            return
        snap = self.snapshot(t)
        if snap is None:
            return
        k = self.ctx_key(snap)
        c = self.cache["ctx"]
        if k["h"] != c["h"] or any(abs(k["q"][n] - c["q"][n]) >= CTX_DQ for n in SITES):
            self.cache["invalid"] = True
            self.start_refresh(t)

    def horizon(self, snap):
        vals = {}
        for s in snap["sites"]:
            vals[s["site"]] = self.pred.model_J(snap, s, self.pred.q_hat(s, s["age_s"]))
        order = sorted(vals, key=vals.get)
        margin = vals[order[1]] - vals[order[0]]
        rate = 0.0
        for n in order[:2]:
            s = next(x for x in snap["sites"] if x["site"] == n)
            hq = s["hist_queue"]
            d1 = sum(abs(b - a) for a, b in zip(hq[:-1], hq[1:])) / max(1, len(hq) - 1)
            rate += S.service_ms(s["svc_idle_ms"], snap["klass"], s["last_cpu"], s["load_k"]) * d1 / s["interval_s"]
        H = UNC_MAX_S if rate <= 0 else margin / rate
        return min(UNC_MAX_S, max(UNC_MIN_S, H))

    def start_refresh(self, t):
        if self.inflight is not None:
            self.pending = True
            return
        snap = self.snapshot(t)
        if snap is None:
            return
        site = self.rule_site(self.rule, snap, t, self.latency)
        self.inflight = dict(t_ctx=t, site=site, ctx=self.ctx_key(snap),
                             H=self.horizon(snap) if self.inval == "unc" else None)
        self.calls.append(dict(t_ctx=t, t_avail=t + self.latency))
        self.push(t + self.latency, "done", None, prio=2)

    def finish_refresh(self, t):
        inf, self.inflight = self.inflight, None
        c = dict(site=inf["site"], t_ctx=inf["t_ctx"], t_avail=t, ctx=inf["ctx"])
        if self.inval == "unc":
            c["valid_until"] = inf["t_ctx"] + inf["H"]
        if self.inval == "ctx":
            snap = self.snapshot(t)
            k = self.ctx_key(snap)
            if k["h"] != inf["ctx"]["h"] or any(abs(k["q"][n] - inf["ctx"]["q"][n]) >= CTX_DQ for n in SITES):
                c["invalid"] = True
                self.pending = True
        self.cache = c
        if self.inval == "ttl":
            self.push(max(t, inf["t_ctx"] + self.w.T), "refresh", None, prio=2)
        elif self.inval == "unc":
            self.push(max(t, c["valid_until"]), "refresh", None, prio=2)
        if self.pending:
            self.pending = False
            self.start_refresh(t)
        elif self.inval == "ctx":
            self.push(inf["t_ctx"] + CTX_MAX_AGE_S, "age_check", inf["t_ctx"], prio=2)

    def imposed_refresh(self, t, k):
        c = self.imposed["calls"][k]
        snap = self.snapshot(t)
        site = self.rule_site(self.rule, snap, t, self.latency) if snap else None
        self.ready[c["t_avail"]] = (site, t)


def ar1_rho(world, best):
    """Lag-1 autocorrelation of reported queues per site, on a reference run (development only)."""
    sim = Sim(world, "CL", best)
    sim.run()
    out = {}
    for n in SITES:
        q = [x[2] for x in sim.hist[n]]
        if len(q) < 10:
            out[n] = 0.9
            continue
        m = sum(q) / len(q)
        v = sum((x - m) ** 2 for x in q)
        out[n] = 0.0 if v == 0 else max(0.0, min(0.999, sum((a - m) * (b - m) for a, b in zip(q[:-1], q[1:])) / v))
    return out
