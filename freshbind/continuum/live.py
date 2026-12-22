"""Live (controller-side) continuum-v2 policies.  Registered in freshbind.testbed.policies.POLICIES.

paired_delay  The SAME heuristic, decided on the SAME initial snapshot, applied only after the decision
              time the LLM arm took for the same request (req_id) in the same block.  It isolates the
              temporal cost of inference from the quality of the choice.  The LLM arm of a block must
              therefore run before its paired_delay arm (enforced by the continuum runner).
llm_v2        LLM decider with anonymised, permutation-balanced site labels and strict parsing, via
              freshbind.continuum.deciders (local Ollama, or remote API only when explicitly enabled).
Both are `slow`: the controller snapshots state under its lock and calls select() outside it, so the
age at application includes the decision time (decisions.jsonl: age_at_application_s).
"""
import itertools
import json
import os
import statistics
import time

from freshbind.testbed.policies import POLICIES, Policy

LABELS = ("A", "B", "C", "D")


def resolve_paired(run_dir, paired_arm):
    """decisions.jsonl of the COMPLETED run of `paired_arm` with the same block and replicate."""
    with open(os.path.join(run_dir, "run.json")) as f:
        me = json.load(f)["run"]
    parent = os.path.dirname(os.path.abspath(run_dir))
    for d in sorted(os.listdir(parent)):
        p = os.path.join(parent, d, "run.json")
        if not os.path.exists(p) or not os.path.exists(os.path.join(parent, d, "DONE")):
            continue
        with open(p) as f:
            r = json.load(f)["run"]
        if r.get("arm") == paired_arm and r["block"] == me["block"] and r["replicate"] == me["replicate"]:
            return os.path.join(parent, d, "decisions.jsonl")
    raise ValueError("paired run %s for block %s not completed yet" % (paired_arm, me["block"]))


class PairedDelay(Policy):
    name = "paired_delay"
    slow = True

    def __init__(self, base_policy="last_value", paired_latency_file=None, paired_arm=None, run_dir=None, **kw):
        Policy.__init__(self, **kw)
        if paired_latency_file is None and paired_arm and run_dir:
            paired_latency_file = resolve_paired(run_dir, paired_arm)
        if not paired_latency_file:
            raise ValueError("paired_delay requires paired_latency_file (decisions.jsonl of the LLM arm)")
        self.base = POLICIES[base_policy](**kw)
        self.lat = {}
        with open(paired_latency_file) as f:
            for line in f:
                d = json.loads(line)
                dec = d.get("decider") or {}
                ms = dec.get("wall_ms")
                if ms is None and d.get("t_decision_computed") and d.get("t_decision_start"):
                    ms = (d["t_decision_computed"] - d["t_decision_start"]) * 1e3
                if ms is not None:
                    self.lat[d["req_id"]] = float(ms)
        if not self.lat:
            raise ValueError("no decision latencies in %s" % paired_latency_file)
        self.median = statistics.median(self.lat.values())

    def select(self, nodes, now, horizon=0.0, request=None):
        node, detail = self.base.select(nodes, now, horizon, request)
        rid = (request or {}).get("req_id")
        ms, src = (self.lat[rid], "paired") if rid in self.lat else (self.median, "median_fallback")
        t0 = time.perf_counter()
        time.sleep(ms / 1e3)
        detail["_decider"] = dict(paired_delay_ms=ms, source=src, slept_ms=(time.perf_counter() - t0) * 1e3,
                                  base=self.base.name)
        return node, detail


class LLMv2(Policy):
    name = "llm_v2"
    slow = True
    HEAD = ("You route one computing request to one of several execution sites. Goal: minimise completion "
            "time; finishing after the deadline of {deadline} ms is penalised.\nRequest size: {points} points.\n"
            "Sites:\n{table}\nAnswer only with JSON: {{\"site\": \"<label>\"}}")

    def __init__(self, backend=None, llm_info="temporal", llm_fallback="last_value", **kw):
        Policy.__init__(self, **kw)
        from freshbind.continuum import deciders
        cfg = dict(backend or {})
        kind = cfg.pop("kind", "ollama")
        cls = dict(ollama=deciders.OllamaBackend, openai=deciders.OpenAIBackend,
                   anthropic=deciders.AnthropicBackend)[kind]
        self.backend = cls(**cfg)
        self.info = llm_info
        self.fallback = POLICIES[llm_fallback](**kw)
        self.k = 0

    def provenance(self):
        return dict(backend=self.backend.describe(), info=self.info, fallback=self.fallback.name, head=self.HEAD)

    def _table(self, order, nodes, now, request):
        pts = ((request or {}).get("params") or {}).get("points")
        rows = []
        for lab, n in zip(LABELS, order):
            if n.last_cpu is None:
                rows.append("- %s: no report yet" % lab)
                continue
            svc = "" if (pts is None or n.us_per_point is None) else ", idle service time %.1f ms" % (
                pts * n.us_per_point / 1000.0)
            row = "- %s: network RTT %.1f ms%s, reported CPU %.0f%%, requests in flight from this controller %d" % (
                lab, n.rtt_ms, svc, n.last_cpu, n.inflight)
            if self.info in ("temporal", "uncertainty"):
                row += ", report age %.1f s, last CPU [%s]%%" % (
                    now - n.sample_ts, ", ".join("%.0f" % v for v in (n.hist8 or [n.last_cpu])[-4:]))
            rows.append(row)
        return "\n".join(rows)

    def select(self, nodes, now, horizon=0.0, request=None):
        perms = list(itertools.permutations(range(len(nodes))))
        perm = perms[self.k % len(perms)]
        self.k += 1
        order = [nodes[i] for i in perm]
        pts = ((request or {}).get("params") or {}).get("points")
        prompt = self.HEAD.format(deadline=(request or {}).get("deadline_ms"), points=pts,
                                  table=self._table(order, nodes, now, request))
        res = self.backend.decide(prompt)
        labels = dict(zip(LABELS, order))
        info = dict(res, perm=list(perm), fallback_used=False)
        if res.get("label") in labels:
            node = labels[res["label"]]
        else:
            info["fallback_used"] = True
            node, _ = self.fallback.select(nodes, now, horizon, request)
        return node, dict(_decider=info)


POLICIES[PairedDelay.name] = PairedDelay
POLICIES[LLMv2.name] = LLMv2
