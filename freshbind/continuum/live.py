"""Live (controller-side) continuum-v2 policies.  Registered in freshbind.testbed.policies.POLICIES.

paired_delay  The SAME heuristic, decided on the SAME initial snapshot, applied only after the decision
              time the LLM arm took for the same request (req_id) in the same block.  It isolates the
              temporal cost of inference from the quality of the choice.  The LLM arm of a block must
              therefore run before its paired_delay arm (enforced by the continuum runner).
llm_v2        LLM decider with anonymised, permutation-balanced site labels and strict parsing, via
              freshbind.continuum.deciders (local Ollama, or remote API only when explicitly enabled).
Both are `slow`: the controller snapshots state under its lock and calls select() outside it, so the
age at application includes the decision time (decisions.jsonl: age_at_application_s).

cv2_<strategy>  The snapshot strategies of freshbind.continuum.strategies applied LIVE, on a snapshot built
              from the controller's NodeViews by live_snapshot() (same schema as the synthetic snapshots),
              so replay, local-LLM benchmark, API characterisation and live arms share one objective and,
              with prompt_format='snapshot', one prompt text.  Requires queue telemetry (agent
              --worker-port, run flag queue_telemetry); without it the arm falls back to its CPU-only
              fallback policy and records fallback_used (no silent substitution).
"""
import itertools
import json
import os
import statistics
import time

from freshbind.testbed.policies import POLICIES, Policy
from freshbind.continuum import snapshot as _snap
from freshbind.continuum import strategies as _strat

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


class NoQueueTelemetry(ValueError):
    pass


def live_snapshot(nodes, now, request=None, labels=LABELS, load_k=0.0, deadline_ms=None):
    """Snapshot (synthetic-snapshot schema, without `hidden`) from live NodeViews.

    svc_idle_ms: request points x calibrated us_per_point (per node); else the worker-measured EWMA of
    execution time (q_svc_ms, mixes classes: recorded as svc_source).  load_k defaults to 0: in the live
    system the queue already carries the load, the CPU-inflation term is a synthetic-model assumption.
    """
    req = request or {}
    pts = (req.get("params") or {}).get("points")
    klass = str(req.get("klass") or ("%s points" % pts if pts is not None else "request"))
    sites = []
    for lab, n in zip(labels, nodes):
        if n.queue is None or n.last_cpu is None or n.queue_ts is None:
            raise NoQueueTelemetry(n.name)
        if pts is not None and n.us_per_point is not None:
            svc, src = pts * n.us_per_point / 1000.0, "calibrated"
        elif (n.qtel or {}).get("q_svc_ms") is not None:
            svc, src = float(n.qtel["q_svc_ms"]), "worker_ewma"
        else:
            raise NoQueueTelemetry("%s: no service-time estimate" % n.name)
        k = min(len(n.hist_queue), len(n.hist8)) or 1
        hq = (n.hist_queue[-k:] or [n.queue])
        hc = (n.hist8[-k:] or [n.last_cpu])
        ht = (n.hist_queue_t[-k:] or [n.queue_ts])
        slots = int((n.qtel or {}).get("q_slots") or n.slots)
        sites.append(dict(site=n.name, label=lab, svc_idle_ms={klass: svc}, svc_source=src, rtt_ms=n.rtt_ms,
                          slots=slots, load_k=load_k, interval_s=n.interval or 5.0,
                          age_s=max(0.0, now - n.queue_ts), last_cpu=n.last_cpu, queue=n.queue,
                          hist_cpu=list(hc), hist_queue=list(hq), hist_age_s=[max(0.0, now - t) for t in ht]))
    sites.sort(key=lambda s: s["label"])
    dl = req.get("deadline_ms", deadline_ms)
    return dict(id=req.get("req_id"), klass=klass, deadline_ms=dl if dl is not None else 1e9, sites=sites,
                meta=dict(live=True))


CV2_STRATEGIES = dict(last_value=_strat.last_value, ewma=_strat.ewma_policy, aoi=_strat.aoi_aware,
                      prediction=_strat.prediction, te_a=_strat.unc_te_a, te_b=_strat.unc_te_b,
                      pred_unc=_strat.pred_unc)


class CV2Strategy(Policy):
    """A synthetic-snapshot strategy applied live (fast: decided under the controller lock)."""
    strategy = None

    def __init__(self, cv2_fallback="last_value", load_k=0.0, deadline_ms=None, **kw):
        Policy.__init__(self, **kw)
        self.fallback = POLICIES[cv2_fallback](**kw)
        self.load_k, self.deadline = load_k, deadline_ms

    def select(self, nodes, now, horizon=0.0, request=None):
        try:
            snap = live_snapshot(nodes, now + horizon, request, load_k=self.load_k, deadline_ms=self.deadline)
        except NoQueueTelemetry as exc:
            node, detail = self.fallback.select(nodes, now, horizon, request)
            detail["_cv2"] = dict(fallback_used=True, reason=str(exc))
            return node, detail
        lab, vals = CV2_STRATEGIES[self.strategy](snap)
        by_label = {s["label"]: s for s in snap["sites"]}
        detail = {s["site"]: dict(J=round(vals[s["label"]], 3), queue=s["queue"], age_s=round(s["age_s"], 4),
                                  last_cpu=s["last_cpu"], svc_ms=round(s["svc_idle_ms"][snap["klass"]], 3),
                                  svc_source=s["svc_source"]) for s in snap["sites"]}
        detail["_cv2"] = dict(fallback_used=False, strategy=self.strategy)
        return next(n for n in nodes if n.name == by_label[lab]["site"]), detail


for _name in CV2_STRATEGIES:
    POLICIES["cv2_" + _name] = type("CV2_" + _name, (CV2Strategy,), dict(name="cv2_" + _name, strategy=_name))


class LLMv2(Policy):
    name = "llm_v2"
    slow = True
    HEAD = ("You route one computing request to one of several execution sites. Goal: minimise completion "
            "time; finishing after the deadline of {deadline} ms is penalised.\nRequest size: {points} points.\n"
            "Sites:\n{table}\nAnswer only with JSON: {{\"site\": \"<label>\"}}")

    def __init__(self, backend=None, llm_info="temporal", llm_fallback="last_value", prompt_format="legacy",
                 load_k=0.0, deadline_ms=None, run_dir=None, **kw):
        """prompt_format: 'legacy' (CPU table of the first live smoke) or 'snapshot' (snapshot.render on
        live_snapshot: the SAME text as the local benchmark and the API characterisation; needs queue
        telemetry, otherwise the request uses the fallback policy and records why)."""
        Policy.__init__(self, **kw)
        if prompt_format not in ("legacy", "snapshot"):
            raise ValueError(prompt_format)
        self.prompt_format, self.load_k, self.deadline = prompt_format, load_k, deadline_ms
        self.run_key = os.path.basename(os.path.abspath(run_dir)) if run_dir else "run"
        self.halted = None          # set when the spending ledger stops the campaign
        from freshbind.continuum import deciders
        cfg = dict(backend or {})
        kind = cfg.pop("kind", "ollama")
        # persistent cross-process spending ledger (paid APIs): the campaign must have been opened with its
        # approved limits beforehand (experiments/continuum_v2/api_ledger.py); unknown campaign = refused.
        if "ledger_campaign" in cfg:
            from freshbind.continuum.ledger import DEFAULT_PATH, Ledger
            cfg["ledger"] = Ledger(cfg.pop("ledger_path", DEFAULT_PATH))
            cfg["campaign"] = cfg.pop("ledger_campaign")
        cls = dict(ollama=deciders.OllamaBackend, openai=deciders.OpenAIBackend,
                   anthropic=deciders.AnthropicBackend)[kind]
        self.backend = cls(**cfg)
        self.info = llm_info
        self.fallback = POLICIES[llm_fallback](**kw)
        self.k = 0

    def provenance(self):
        return dict(backend=self.backend.describe(), info=self.info, fallback=self.fallback.name,
                    prompt_format=self.prompt_format,
                    head=self.HEAD if self.prompt_format == "legacy" else _snap.PROMPT_HEAD)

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
            if n.queue is not None:
                row += ", reported queue %d" % n.queue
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
        if self.prompt_format == "snapshot":
            try:
                snap = live_snapshot(order, now, request, load_k=self.load_k, deadline_ms=self.deadline)
            except NoQueueTelemetry as exc:
                node, _ = self.fallback.select(nodes, now, horizon, request)
                return node, dict(_decider=dict(fallback_used=True, reason="no_queue_telemetry: %s" % exc,
                                                perm=list(perm)))
            hints = _strat.uncertainty_hints(snap) if self.info == "uncertainty" else None
            prompt = _snap.render(snap, self.info, hints)
        else:
            pts = ((request or {}).get("params") or {}).get("points")
            prompt = self.HEAD.format(deadline=(request or {}).get("deadline_ms"), points=pts,
                                      table=self._table(order, nodes, now, request))
        res = None
        if getattr(self.backend, "ledger", None) is not None and self.halted is None:
            from freshbind.continuum.ledger import AlreadyDone, BudgetStop
            try:
                res = self.backend.decide(prompt, request_key="%s/%s" % (self.run_key, (request or {}).get(
                    "req_id", self.k)))
            except BudgetStop as exc:     # automatic stop: no further paid calls in this process
                self.halted = str(exc)
            except AlreadyDone:
                res = dict(label=None, reason="already_billed")
        elif self.halted is None:
            res = self.backend.decide(prompt)
        if res is None:                   # run truncated by the ledger: recorded, the analysis excludes it
            node, _ = self.fallback.select(nodes, now, horizon, request)
            return node, dict(_decider=dict(fallback_used=True, reason="ledger_stop", ledger=self.halted,
                                            perm=list(perm)))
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
