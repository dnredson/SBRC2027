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

EPS = 0.05


class NodeView(object):
    __slots__ = ("name", "speed", "slots", "rtt_ms", "us_per_point", "last_cpu", "sample_ts", "recv_ts", "seq", "history", "ewma",
                 "inflight", "truth_cpu", "truth_ts")

    def __init__(self, name, speed=1.0, slots=1, rtt_ms=0.0, us_per_point=None):
        self.name, self.speed, self.slots = name, float(speed), max(1, int(slots))
        self.rtt_ms = float(rtt_ms or 0.0)
        self.us_per_point = None if us_per_point is None else float(us_per_point)
        self.last_cpu = self.sample_ts = self.recv_ts = self.ewma = None
        self.seq = 0
        self.history = []  # last K+1 delivered cpu values (oldest first)
        self.inflight = 0
        self.truth_cpu = self.truth_ts = None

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
            if timed:
                cost = n.rtt_ms + points * n.us_per_point / 1000.0 / max(EPS, 1.0 - u / 100.0)
            else:
                cost = 1.0 / (n.speed * max(EPS, 1.0 - u / 100.0))
            detail[n.name] = dict(u_hat=round(u, 3), cost=round(cost, 5),
                                  age_s=None if n.sample_ts is None else round(now - n.sample_ts, 4),
                                  last_cpu=n.last_cpu, inflight=n.inflight)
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


POLICIES = {c.name: c for c in (RoundRobin, LastValue, Ewma, AoIAware, FreshBindStat, FreshBindML, Oracle)}
