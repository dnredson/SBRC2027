"""Strategy families evaluated on identical causal snapshots (replay arm).

Every strategy returns a site label.  None of them reads `hidden` except `oracle` (privileged
reference) and the hindsight references `best_fixed`/`best_fixed_class`, which are computed on a
DIFFERENT (training) snapshot set unless explicitly marked as in-sample.

Objective (fixed before evaluation): J = completion + w * max(0, completion - deadline), with
completion = RTT + service(class, cpu) * (queue + 1) / slots   (freshbind/continuum/snapshot.py).
Uncertainty enters through the convex deadline penalty: E[J] under Laplace(center, r) on the queue.

Uncertainty estimators on the queue use the functional forms of the frozen v1 estimators:
  te_a : r = D1 * f(age/T)  (mean absolute successive difference, sqrt growth, capped at 2)
  te_b : r = mean |q_t - q_{t-k}| at the lag closest to the age (empirical structure function)
They are re-applied to the queue variable, NOT the frozen CPU models; this is stated wherever used.
"""
import math

from freshbind.continuum.snapshot import completion_ms, objective, score, site_profile, service_ms

ALPHA_EWMA = 0.3
LAPLACE_Q = [-3.0, -2.0, -1.4, -1.0, -0.6, -0.3, 0.0, 0.3, 0.6, 1.0, 1.4, 2.0, 3.0]
_w = [math.exp(-abs(z)) for z in LAPLACE_Q]
LAPLACE_W = [w / sum(_w) for w in _w]


def _J(snap, s, cpu, q):
    return objective(site_profile(s), snap["klass"], cpu, q, snap["deadline_ms"])


def _EJ(snap, s, cpu, center, r):
    if r <= 0:
        return _J(snap, s, cpu, center)
    return sum(w * _J(snap, s, cpu, max(0.0, center + r * z)) for z, w in zip(LAPLACE_Q, LAPLACE_W))


def _argmin(snap, f):
    vals = {s["label"]: f(s) for s in snap["sites"]}
    return min(sorted(vals), key=vals.get), vals


def ewma(xs, a=ALPHA_EWMA):
    m = xs[0]
    for x in xs[1:]:
        m = a * x + (1 - a) * m
    return m


def te_a_r(s):
    h = s["hist_queue"]
    d1 = sum(abs(b - a) for a, b in zip(h[:-1], h[1:])) / max(1, len(h) - 1)
    ratio = max(0.0, s["age_s"]) / s["interval_s"]
    return d1 * (ratio if ratio <= 1 else min(math.sqrt(ratio), 2.0))


def te_b_r(s):
    h = s["hist_queue"]
    k = max(1, min(len(h) - 1, int(round(s["age_s"] / s["interval_s"])) or 1))
    diffs = [abs(h[i] - h[i - k]) for i in range(k, len(h))]
    return sum(diffs) / len(diffs) if diffs else 0.0


def predict_q(s):
    """Least-squares trend of the last 4 queue reports extrapolated to the decision instant."""
    ys = s["hist_queue"][-4:]
    ts = [-a for a in s["hist_age_s"][-4:]]
    tm, ym = sum(ts) / len(ts), sum(ys) / len(ys)
    vt = sum((t - tm) ** 2 for t in ts)
    slope = sum((t - tm) * (y - ym) for t, y in zip(ts, ys)) / vt if vt > 0 else 0.0
    return max(0.0, ys[-1] + slope * s["age_s"])


def predict_cpu(s):
    return min(99.0, max(1.0, ewma(s["hist_cpu"])))


class RoundRobin(object):
    name = "round_robin"

    def __init__(self):
        self.i = -1

    def choose(self, snap):
        self.i += 1
        return [s["label"] for s in snap["sites"] if s["site"] == ("mist", "fog", "cloud")[self.i % 3]][0], {}


def last_value(snap):
    return _argmin(snap, lambda s: _J(snap, s, s["last_cpu"], s["queue"]))


def ewma_policy(snap):
    return _argmin(snap, lambda s: _J(snap, s, ewma(s["hist_cpu"]), ewma(s["hist_queue"])))


def aoi_aware(snap, lam=1.0):
    """Last value plus an age-proportional queue allowance: q + lam * age/T (no history model)."""
    return _argmin(snap, lambda s: _J(snap, s, s["last_cpu"], s["queue"] + lam * s["age_s"] / s["interval_s"]))


def prediction(snap):
    return _argmin(snap, lambda s: _J(snap, s, predict_cpu(s), predict_q(s)))


def unc_te_a(snap):
    return _argmin(snap, lambda s: _EJ(snap, s, s["last_cpu"], s["queue"], te_a_r(s)))


def unc_te_b(snap):
    return _argmin(snap, lambda s: _EJ(snap, s, s["last_cpu"], s["queue"], te_b_r(s)))


def pred_unc(snap):
    return _argmin(snap, lambda s: _EJ(snap, s, predict_cpu(s), predict_q(s), te_a_r(s)))


def oracle(snap):
    return _argmin(snap, lambda s: _J(snap, s, s["hidden"]["cpu_now"], s["hidden"]["queue_now"]))


def uncertainty_hints(snap):
    """What the LLM 'uncertainty' level receives: center (prediction), TE-A r and E[J]."""
    out = {}
    for s in snap["sites"]:
        c, r = predict_q(s), te_a_r(s)
        out[s["label"]] = dict(center_q=round(c, 2), r_q=round(r, 2), J=round(_EJ(snap, s, predict_cpu(s), c, r), 1))
    return out


def fit_best_fixed(train, per_class=False):
    """Hindsight static choice by tier name, fitted on a training set (mean hidden objective)."""
    acc = {}
    for snap in train:
        key = snap["klass"] if per_class else "all"
        for s in snap["sites"]:
            sc = score(snap, s["label"])["objective"]
            acc.setdefault(key, {}).setdefault(s["site"], []).append(sc)
    return {k: min(v, key=lambda site: sum(v[site]) / len(v[site])) for k, v in acc.items()}


def fixed_choice(table, per_class=False):
    def choose(snap):
        site = table[snap["klass"] if per_class else "all"]
        return next(s["label"] for s in snap["sites"] if s["site"] == site), {}
    return choose


HEURISTICS = dict(last_value=last_value, ewma=ewma_policy, aoi_aware=aoi_aware, prediction=prediction,
                  unc_te_a=unc_te_a, unc_te_b=unc_te_b, pred_unc=pred_unc, oracle=oracle)


__all__ = ["HEURISTICS", "RoundRobin", "fit_best_fixed", "fixed_choice", "uncertainty_hints", "completion_ms",
           "service_ms"]
