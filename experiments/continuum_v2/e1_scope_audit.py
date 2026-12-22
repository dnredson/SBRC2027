"""Post-hoc audit for commit 0ce0e12. Offline only. Run as a module from the project root."""
from hashlib import sha256
import json
from pathlib import Path
from statistics import mean

from experiments.continuum_v2 import e1_analyze as A
from experiments.continuum_v2 import e1_sim as E

DATA = Path("data/continuum_v2/e1/E1-S20261222")
REF = Path("analysis/continuum_v2/e1_E1-S20261222.json")
SEEDS = (201, 202, 203)


def check(ok, what):
    if not ok:
        raise ValueError(what)


class TracedControl(E.Sim):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.context_times = []
        self.empty = []

    def ant_decide(self, t_ctx, snap):
        self.context_times.append(t_ctx)
        if not self.latency_trace:
            self.empty.append(t_ctx)
        return super().ant_decide(t_ctx, snap)


class LoggedPolicy(E.Sim):
    """Reconstruct report delivery order (including ties) from original decisions."""
    def __init__(self, seed, src, heuristic):
        super().__init__(E.World(seed), src["spec"], heuristic)
        self.trace = {c["t_ctx"]: c for c in src["calls"]}
        self.before_delivery = set()

    def ant_decide(self, t_ctx, snap):
        row = self.trace[t_ctx]
        prompt = E.S.render(snap, E.LLM_INFO, E.ST.uncertainty_hints(snap))
        check(sha256(prompt.encode()).hexdigest()[:16] == row["prompt_sha"], "original prompt")
        if any(t == t_ctx and k == "deliver" for t, _, k, _ in self.ev):
            self.before_delivery.add(t_ctx)
        return E.site_of(snap, row["label"]), row["wall_ms"]/1000, row


class FixedSchedule(E.Sim):
    """Diagnostic only: import refresh and hit/miss decisions from the LLM path.

    Reproduce the source ordering of reports and ticks at equal times. The comparison
    arms do not consult the original site choices or costs.
    """
    def __init__(self, seed, src, heuristic, decider, before):
        self.before = before
        super().__init__(E.World(seed), dict(kind="audit", trigger="ttl"), heuristic)
        self.decider = decider
        self.avail = {r["rid"]: r.get("t_avail") for r in src["records"]}
        self.times = {c["t_ctx"]: c["wall_ms"]/1000 for c in src["calls"]}
        self.source_calls = {c["t_ctx"]: c for c in src["calls"]}
        self.saved = {}
        check(len(self.times)==len(src["calls"]), "multiple refreshes at same time")

    def push(self, t, kind, payload=None):
        super().push(t, kind, payload)
        if kind == "req" and payload[0] == len(self.w.requests)-1:
            for t0 in self.times:
                E.heapq.heappush(self.ev, (t0, -1 if t0 in self.before else float("inf"), "ant_tick", None))

    def start_refresh(self, t):
        snap = self.snapshot(t)
        if self.decider == "llm":
            row = self.source_calls[t]
            prompt = E.S.render(snap, E.LLM_INFO, E.ST.uncertainty_hints(snap))
            check(sha256(prompt.encode()).hexdigest()[:16] == row["prompt_sha"], "prompt mismatch")
            target = E.site_of(snap, row["label"])
        elif self.decider == "oracle":
            target = self.oracle_site(t, 1.0)[0]
        else:
            target = E.site_of(snap, E.heuristic_label(self.heur, snap))
        self.saved[t + self.times[t]] = (target, t)

    def on_request(self, t, i, f):
        self.o_arrival[i] = self.oracle_site(t, f)
        avail = self.avail[i]
        if avail is None:
            snap = self.snapshot(t)
            target = E.site_of(snap, E.heuristic_label(self.heur, snap))
            self.dispatch(t, i, t, f, target, "fallback_heur")
        else:
            check(avail <= t and avail in self.saved, "invalid cached completion time")
            target, ctx = self.saved[avail]
            self.dispatch(t, i, t, f, target, "cache_" + self.decider,
                          t_ctx=ctx, extra=dict(t_avail=avail))


def record(seed, policy):
    return json.loads((DATA / ("%s-seed%d.json" % (policy, seed))).read_bytes())


def audit():
    meta = json.loads((DATA / "meta.json").read_bytes())
    check(sha256(Path(E.__file__).read_bytes()).hexdigest() == meta["code_sha"], "simulator changed")
    ref = json.loads(REF.read_bytes())
    out = dict(fixed_schedule={}, contrasts={}, rates={}, schedule={}, feedback={}, checks={})
    runs = {}
    start, end = E.WARMUP_S, E.WARMUP_S + E.DURATION_S
    for seed in SEEDS:
        for pol in ("H_imm","O_inst","A_H_ttl","A_O_ttl","A_O_ctx","A_O_unc",
                    "A_LLM_ttl","A_LLM_ctx","A_LLM_unc","LLM_sync"):
            obj = runs[pol, seed] = record(seed, pol)
            check(obj["seed"] == seed and obj["policy"] == pol, "label")
            rows = obj["records"]
            check(all(start <= r["t_req"] < end for r in rows), "request outside window")
            keys = lambda rr: sorted((r["rid"],r["t_req"],r["factor"]) for r in rr)
            check(keys(rows) == keys(runs["H_imm",seed]["records"]), "unpaired")
            check(abs(mean(r["J"] for r in rows) - ref["per_seed"][pol][str(seed)]["J"]) < 1e-8, pol)
    for comp, expected in ref["contrasts"].items():
        a,b = comp.split(" - ")
        if (a, SEEDS[0]) not in runs or (b, SEEDS[0]) not in runs:
            continue
        result = A.paired_diff_ci(runs, a, b, SEEDS)
        check(result == expected, comp)
        out["contrasts"][comp] = result
    for gate in ("ttl","ctx","unc"):
        pol = "A_LLM_" + gate
        calls = [c for s in SEEDS for c in runs[pol,s]["calls"]]
        rows = [r for s in SEEDS for r in runs[pol,s]["records"]]
        window = [c for c in calls if start <= c["t_ctx"] < end]
        out["rates"][gate] = dict(published_hz=ref["pooled"][pol]["refresh_per_s"],
            all_calls=len(calls), starts_in_window=len(window), requests=len(rows),
            starts_per_sec=len(window)/(E.DURATION_S*len(SEEDS)),
            starts_per_request=len(window)/len(rows),
            wall_sec_per_request=sum(c["wall_ms"] for c in window)/1000/len(rows))
        ties = {}
        for seed in SEEDS:
            orig = LoggedPolicy(seed, runs[pol,seed], meta["heur"])
            check(orig.run() == runs[pol,seed]["records"], "original LLM replay")
            ties[seed] = orig.before_delivery
            sim = FixedSchedule(seed, runs[pol,seed], meta["heur"], "llm", ties[seed])
            check(sim.run() == runs[pol,seed]["records"], "LLM trace mismatch")
            for ctrl in (["A_O_ttl", "A_H_ttl"] if gate=="ttl" else ["A_O_"+gate]):
                src = runs[pol,seed]["calls"]
                times = [c["t_ctx"] for c in src]
                sim = TracedControl(E.World(seed), E.POLICIES[ctrl], meta["heur"],
                                    latency_trace=[c["wall_ms"] for c in src])
                got = sim.run()
                check(got == runs[ctrl,seed]["records"], "control mismatch: %s %s" % (seed,ctrl))
                registered = set(round(t, 8) for t in times if start <= t < end)
                regenerated = set(round(t, 8) for t in sim.context_times if start <= t < end)
                out["schedule"][ctrl + "_" + str(seed)] = dict(
                    source=len(times), control=len(sim.context_times), exhausted=len(sim.empty),
                    exhausted_in_window=sum(start<=t<end for t in sim.empty),
                    exhausted_before_last_request=sum(t <= max(r["t_req"] for r in got) for t in sim.empty),
                    unmatched_source_window=len(registered-regenerated),
                    unmatched_control_window=len(regenerated-registered),
                    same_timestamps=times==sim.context_times)
        for match, decider in (("A_H_", "heur"), ("A_O_", "oracle")):
            tag = "audit_" + match + gate
            for seed in SEEDS:
                sim = FixedSchedule(seed, runs[pol,seed], meta["heur"], decider, ties[seed])
                records = sim.run()
                if gate == "ttl":
                    check(records == runs[match+gate,seed]["records"], "TTL replication")
                runs[tag,seed] = {"records":records}
            out["fixed_schedule"][match+gate] = {
                "mean_J":mean(r["J"] for s in SEEDS for r in runs[tag,s]["records"]),
                "minus_immediate":A.paired_diff_ci(runs, tag, "H_imm", SEEDS),
                "minus_llm":A.paired_diff_ci(runs, tag, pol, SEEDS)}
        out["fixed_schedule"]["EWMA_vs_stale_oracle_"+gate] = A.paired_diff_ci(
            runs, "audit_A_H_"+gate, "audit_A_O_"+gate, SEEDS)
    # Split the published cross-policy Delta into within-run drift and prior routing feedback.
    for seed in SEEDS:
        base = mean(r["phi_dispatch"] for r in runs["O_inst",seed]["records"])
        values = {}
        for delay in E.ORACLE_DELAYS_MS:
            rr = E.Sim(E.World(seed), dict(kind="oracle_delay"), meta["heur"], fixed_delay_ms=delay).run()
            at_arrival = mean(r["oracle_inst_J"] for r in rr)
            at_dispatch = mean(r["phi_dispatch"] for r in rr)
            values[delay] = dict(delta=base-at_dispatch, history=base-at_arrival, drift=at_arrival-at_dispatch)
            check(abs(values[delay]["delta"] - ref["theory"][str(seed)][str(delay)]["delta"]) < 1e-8, "Delta")
        out["feedback"][seed] = values
    out["checks"] = dict(paired_contrasts=len(out["contrasts"]), controls=len(out["schedule"]),
                         arm_seed_means=30, llm_trace_runs=9, drift_cells=len(SEEDS)*len(E.ORACLE_DELAYS_MS))
    return out


if __name__ == "__main__":
    print(json.dumps(audit(), sort_keys=True, indent=2, allow_nan=False))
