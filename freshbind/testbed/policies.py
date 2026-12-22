"""Binding strategies.  Pure Python (runs anywhere the controller runs).

All load-aware strategies estimate each node's utilisation u_hat and select
argmin of the expected service-time factor  1 / (speed * max(eps, 1 - u_hat/100)),
so heterogeneous nodes are compared consistently (speed from calibration).
Optionally the controller's own in-flight dispatches are added to u_hat as
inflight_weight * inflight * 100 / slots (same rule for every strategy except
Round Robin), which prevents herding between telemetry updates.

If the node carries calibration (us_per_point, rtt_ms) and the request carries
params.points, the cost is the expected completion time in ms instead:
  rtt_ms + points * us_per_point / 1000 / max(eps, 1 - u_hat/100)
which lets a fast-but-distant Cloud be weighed against slower nearby nodes.

`horizon` (select(..., horizon=d)) evaluates ages at now + d: with an expected
decision delay d, the risk models receive the age the telemetry will have when
the decision is applied (delay compensation).

Risk-aware strategies add lambda * r, where r is the predicted absolute error of
the last value (pp) from a frozen model:
  aoi_aware      : r = age-only lookup (reference-stat-age.json)
  freshbind_stat : r = age x last CPU x message-volatility lookup (freshbind-stat.json)
  freshbind_ml   : r = frozen Gradient Boosting, portable JSON (freshbind-ml-gb-a3)
None of them uses information from after the decision instant.  `oracle` uses
the privileged ground-truth stream and is a reference, not a deployable policy.
"""
import math
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from freshbind.portable_trees import PortableTrees  # noqa: E402
from freshbind.stat_model import StatModel  # noqa: E402
from freshbind.decision_rule import cost as _c_v2  # noqa: E402

EPS = 0.05


class NodeView(object):
    __slots__ = ("name", "speed", "slots", "rtt_ms", "us_per_point", "last_cpu", "sample_ts", "recv_ts", "seq", "history", "ewma",
                 "inflight", "truth_cpu", "truth_ts", "hist8", "hist8_t", "interval", "local",
                 # observation store (selective refresh): provenance of (last_cpu, sample_ts)
                 "sample_seq", "obs_source", "obs_id", "obs_uses", "probe_addr",
                 # continuum-v2 queue telemetry (worker-reported, via the agent push): None when not deployed
                 "queue", "queue_ts", "hist_queue", "hist_queue_t", "qtel")

    def __init__(self, name, speed=1.0, slots=1, rtt_ms=0.0, us_per_point=None):
        self.name, self.speed, self.slots = name, float(speed), max(1, int(slots))
        self.rtt_ms = float(rtt_ms or 0.0)
        self.us_per_point = None if us_per_point is None else float(us_per_point)
        self.last_cpu = self.sample_ts = self.recv_ts = self.ewma = None
        self.seq = 0
        self.history = []  # last K+1 delivered cpu values (oldest first)
        self.inflight = 0
        self.truth_cpu = self.truth_ts = None
        self.hist8, self.hist8_t, self.interval, self.local = [], [], None, None
        self.sample_seq, self.obs_source, self.obs_id, self.obs_uses, self.probe_addr = None, None, None, 0, None
        self.queue = self.queue_ts = self.qtel = None
        self.hist_queue, self.hist_queue_t = [], []

    def msg_features(self):
        h = self.history
        nan = float("nan")
        if len(h) < 2:
            return dict(msg_delta1=nan, msg_absdelta_mean=nan, msg_std=nan)
        diffs = [abs(b - a) for a, b in zip(h[:-1], h[1:])]
        m = sum(h) / len(h)
        return dict(msg_delta1=h[-1] - h[-2], msg_absdelta_mean=sum(diffs) / len(diffs),
                    msg_std=math.sqrt(sum((v - m) ** 2 for v in h) / len(h)))


class Policy(object):
    name = "base"
    needs_truth = False
    cost_v2 = False          # True: timed cost uses the convex, monotone decision-rule v2 factor

    def __init__(self, seed=0, inflight_weight=0.0, **_):
        self.rnd = random.Random(seed)
        self.inflight_weight = inflight_weight

    def estimate(self, node, now):
        raise NotImplementedError

    def select(self, nodes, now, horizon=0.0, request=None):
        best, best_cost, detail = [], None, {}
        points = None
        if request and isinstance(request.get("params"), dict):
            points = request["params"].get("points")
        timed = points is not None and all(n.us_per_point is not None for n in nodes)
        for n in nodes:
            u = self.estimate(n, now + horizon)
            if u is None:  # no telemetry yet: treat as unknown-but-idle, explored first
                u = 0.0
            u = min(100.0, max(0.0, u + self.inflight_weight * n.inflight * 100.0 / n.slots))
            if timed and self.cost_v2:
                cost = n.rtt_ms + points * n.us_per_point / 1000.0 * _c_v2(u)
            elif timed:
                cost = n.rtt_ms + points * n.us_per_point / 1000.0 / max(EPS, 1.0 - u / 100.0)
            else:
                cost = 1.0 / (n.speed * max(EPS, 1.0 - u / 100.0))
            detail[n.name] = dict(u_hat=round(u, 3), cost=round(cost, 5),
                                  age_s=None if n.sample_ts is None else round(now - n.sample_ts, 4),
                                  last_cpu=n.last_cpu, inflight=n.inflight, queue=n.queue)
            if best_cost is None or cost < best_cost - 1e-12:
                best, best_cost = [n], cost
            elif abs(cost - best_cost) <= 1e-12:
                best.append(n)
        return self.rnd.choice(best), detail


class RoundRobin(Policy):
    name = "round_robin"

    def __init__(self, **kw):
        Policy.__init__(self, **kw)
        self.i = -1

    def select(self, nodes, now, horizon=0.0, request=None):
        self.i = (self.i + 1) % len(nodes)
        return nodes[self.i], {}


class LastValue(Policy):
    name = "last_value"

    def estimate(self, node, now):
        return node.last_cpu


class LastValueV2(LastValue):
    """Last Value with the decision-rule v2 cost (freshbind/decision_rule.py); used by the refresh pilot."""
    name = "last_value_v2"
    cost_v2 = True


class FixedRoute(LastValueV2):
    """Fixed-route diagnostic: computes exactly what last_value_v2 computes (same costs, same tie-break draws, so
    the in-lock decision work is identical across arms), records that choice as the shadow decision, and then
    dispatches to --fixed-node.  Only the destination differs from last_value_v2."""
    name = "fixed"

    def __init__(self, fixed_node=None, **kw):
        LastValueV2.__init__(self, **kw)
        if not fixed_node:
            raise ValueError("policy 'fixed' requires fixed_node")
        self.fixed_node = fixed_node

    def select(self, nodes, now, horizon=0.0, request=None):
        shadow, detail = LastValueV2.select(self, nodes, now, horizon, request)
        target = [n for n in nodes if n.name == self.fixed_node]
        if len(target) != 1:
            raise ValueError("fixed node %r not in node list" % self.fixed_node)
        detail["_shadow"] = shadow.name
        return target[0], detail


class Ewma(Policy):
    name = "ewma"

    def estimate(self, node, now):
        return node.ewma


class RiskAware(Policy):
    model_file = None

    def __init__(self, model_dir="models/freshbind-v0", risk_lambda=1.0, **kw):
        Policy.__init__(self, **kw)
        self.risk_lambda = risk_lambda
        path = os.path.join(model_dir, self.model_file)
        with open(path) as f:
            text = f.read()
        self.model = PortableTrees(text) if path.endswith(".portable.json") else StatModel.from_json(text)

    def estimate(self, node, now):
        if node.last_cpu is None:
            return None
        sample = dict(age_s=now - node.sample_ts, last_cpu=node.last_cpu)
        sample.update(node.msg_features())
        return node.last_cpu + self.risk_lambda * self.model.predict_one(sample)


class AoIAware(RiskAware):
    name = "aoi_aware"
    model_file = "reference-stat-age.json"


class FreshBindStat(RiskAware):
    name = "freshbind_stat"
    model_file = "freshbind-stat.json"


class FreshBindML(RiskAware):
    name = "freshbind_ml"
    model_file = "freshbind-ml-gb-a3.portable.json"


class Oracle(Policy):
    name = "oracle"
    needs_truth = True

    def estimate(self, node, now):
        return node.truth_cpu


# ---------------------------------------------------------------- v1 (E0.6a) uncertainty-aware strategies
def node_features(node, now):
    """Causal features of one node at decision time (same definitions as experiments/e06a)."""
    from freshbind.causal_features import descriptor_to_features, message_features
    f = dict(age_s=max(0.0, now - node.sample_ts), last_cpu=node.last_cpu,
             period_s=node.interval or 0.0)
    f.update(message_features(node.hist8 or [node.last_cpu], node.hist8_t or [node.sample_ts]))
    f.update(descriptor_to_features(node.local))
    return f


class UncertaintyAware(Policy):
    """argmin over nodes of E[cost(center + r Z)], Z ~ Laplace(0,1) (decision rule v2, freshbind/decision_rule.py).

    center = last value (or a reconstructed state for cpu_* variants) + in-flight correction;
    r      = predicted absolute error of the last value from a frozen v1 estimator.
    cost   = expected completion time (timed, calibrated nodes) or the 1/(speed (1-u)) factor.
    """
    risk_name = None      # key in load_v1(): age_only, te_a, te_b, gb_rel_b, gb_rel_a
    center_name = None    # None (last value) or cpu_gb_rel_b

    def __init__(self, v1_dir="models/freshbind-v1", **kw):
        Policy.__init__(self, **kw)
        from freshbind.uncertainty import load_v1
        self.models = load_v1(v1_dir)

    def scale_center(self, node, now):
        f = node_features(node, now)
        center = node.last_cpu if self.center_name is None else self.models[self.center_name].cpu(f)
        r = 0.0 if self.risk_name is None else self.models[self.risk_name].risk(f)
        return center, r

    def select(self, nodes, now, horizon=0.0, request=None):
        # decision rule v2 (freshbind/decision_rule.py): monotone in center and r; see E0.6b PROTOCOL section 3
        from freshbind.decision_rule import cost as c_v2, score as expected_cost
        points = None
        if request and isinstance(request.get("params"), dict):
            points = request["params"].get("points")
        timed = points is not None and all(n.us_per_point is not None for n in nodes)
        best, best_cost, detail = [], None, {}
        for n in nodes:
            if n.last_cpu is None:
                center, r = 0.0, 0.0
            else:
                center, r = self.scale_center(n, now + horizon)
            center = min(100.0, max(0.0, center + self.inflight_weight * n.inflight * 100.0 / n.slots))
            if timed:
                fn = lambda u, n=n: n.rtt_ms + points * n.us_per_point / 1000.0 * c_v2(u)
            else:
                fn = lambda u, n=n: c_v2(u) / n.speed
            cost = expected_cost(center, r, cost_fn=fn)
            detail[n.name] = dict(center=round(center, 3), r=round(r, 3), cost=round(cost, 5),
                                  age_s=None if n.sample_ts is None else round(now - n.sample_ts, 4),
                                  last_cpu=n.last_cpu, inflight=n.inflight, queue=n.queue)
            if best_cost is None or cost < best_cost - 1e-12:
                best, best_cost = [n], cost
            elif abs(cost - best_cost) <= 1e-12:
                best.append(n)
        return self.rnd.choice(best), detail


class UncAge(UncertaintyAware):
    name, risk_name = "unc_age", "age_only"


class UncTEA(UncertaintyAware):
    name, risk_name = "unc_te_a", "te_a"


class UncTEB(UncertaintyAware):
    name, risk_name = "unc_te_b", "te_b"


class UncGBRel(UncertaintyAware):
    name, risk_name = "unc_gb_rel", "gb_rel_b"


class CpuGB(UncertaintyAware):
    name, center_name = "cpu_gb", "cpu_gb_rel_b"


class CpuUncTEB(UncertaintyAware):
    name, risk_name, center_name = "cpu_unc_te_b", "te_b", "cpu_gb_rel_b"


POLICIES = {c.name: c for c in (RoundRobin, LastValue, LastValueV2, FixedRoute, Ewma, AoIAware, FreshBindStat, FreshBindML, Oracle,
                                UncAge, UncTEA, UncTEB, UncGBRel, CpuGB, CpuUncTEB)}
try:  # optional LLM decider (needs network access to an Ollama server)
    from freshbind.testbed.llm_decider import LLMDecider
    POLICIES[LLMDecider.name] = LLMDecider
except ImportError:  # pragma: no cover
    pass
try:  # continuum-v2 live policies (paired-delay control, anonymised LLM decider)
    import freshbind.continuum.live  # noqa: F401  (registers paired_delay, llm_v2)
except ImportError:  # pragma: no cover
    pass
