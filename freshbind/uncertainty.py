"""Runtime use of the frozen v1 estimators and the uncertainty-aware decision rule
(pure Python, >= 3.6).

Estimators return the predicted absolute error r of the last delivered value (pp);
the direct-CPU predictor returns an estimate of the current utilisation.
expected_cost(cost_fn, center, r) integrates a node's cost over
U ~ Laplace(center, b=r) (E|U - center| = r) clipped to [0, 100], with a fixed
41-point quadrature.  With r = 0 it reduces to cost_fn(center).
"""
import json
import math
import os

from freshbind.dfunction import LAGS_S, predict as d_predict
from freshbind.frozen import Linear
from freshbind.portable_hgb import PortableHGB

_Q = [i * 0.3 for i in range(-20, 21)]
_W = [0.5 * math.exp(-abs(x)) for x in _Q]
_S = sum(_W)
_W = [w / _S for w in _W]


def expected_cost(cost_fn, center, r):
    if not r or r <= 0:
        return cost_fn(center)
    return sum(w * cost_fn(min(100.0, max(0.0, center + r * x))) for x, w in zip(_Q, _W))


def _nan(x):
    return x is None or (isinstance(x, float) and math.isnan(x))


class AgeOnly(object):
    def __init__(self, spec):
        self.lin = Linear(spec)

    def risk(self, f):
        return self.lin.predict_one(f)


class TEA(object):
    def __init__(self, spec, fallback):
        self.fallback = fallback

    def risk(self, f):
        D1, T, age = f.get("a_D1"), f.get("period_s"), f.get("age_s")
        if _nan(D1) or not T:
            return self.fallback.risk(f)
        r = max(age, 0.0) / T
        return min(100.0, D1 * (r if r <= 1 else min(math.sqrt(r), 2.0)))


class TEB(object):
    def __init__(self, spec, fallback):
        self.fallback = fallback
        self.window = spec["window_s"]

    def risk(self, f):
        curve = [None if _nan(f.get("b%d_D%g" % (self.window, l))) else f["b%d_D%g" % (self.window, l)]
                 for l in LAGS_S]
        p = d_predict(curve, f["age_s"])
        return self.fallback.risk(f) if p is None else min(100.0, p)


class HGBRisk(object):
    def __init__(self, spec):
        self.m = PortableHGB(spec)

    def risk(self, f):
        return self.m.predict_one(f)

    def cpu(self, f):
        return self.m.predict_one(f)


def load_v1(model_dir):
    def spec(name):
        with open(os.path.join(model_dir, name)) as fh:
            return json.load(fh)
    age = AgeOnly(spec("age_only.json"))
    out = dict(age_only=age, te_a=TEA(spec("te_a.json"), age), te_b=TEB(spec("te_b.json"), age))
    for name in ("gb_rel_b", "gb_rel_a", "cpu_gb_rel_b"):
        path = os.path.join(model_dir, name + ".portable.json")
        if os.path.exists(path):
            out[name] = HGBRisk(spec(name + ".portable.json"))
    return out
