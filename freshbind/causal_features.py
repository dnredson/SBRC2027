"""Online (pure Python, >= 3.6) versions of the E0.6a causal features.

Must match experiments/e06a/features.py (tested in experiments/e06a/test_e06a.py):
  message_features(values, times)  -> scenario A, last K=8 delivered messages (oldest..newest)
  LocalDescriptor                  -> scenario B, computed on the device from 4 Hz samples
The device window is count-based (W / 0.25 s samples); offline is time-based.  On the
physical traces the D(tau) difference is <= 0.20 pp (analysis/e06a/audit).
"""
import collections
import math

from freshbind.dfunction import LAGS_S, DTracker

K_MSG = 8
NAN = float("nan")


def _mean(xs):
    return sum(xs) / len(xs) if xs else NAN


def message_features(values, times):
    v, t = list(values)[-K_MSG:], list(times)[-K_MSG:]
    n = len(v)
    out = dict(a_n=float(n), a_mean=_mean(v))
    if n >= 2:
        m = out["a_mean"]
        var = sum((x - m) ** 2 for x in v) / n
        std = math.sqrt(var)
        dif = [abs(b - a) for a, b in zip(v[:-1], v[1:])]
        out.update(a_std=std, a_mad1=_mean(dif), a_center=v[-1] - _mean(v[:-1]))
    else:
        out.update(a_std=NAN, a_mad1=NAN, a_center=NAN)
        var = 0.0
    if n >= 3:
        tm, m = _mean(t), out["a_mean"]
        vt = sum((x - tm) ** 2 for x in t) / n
        cov = sum((x - tm) * (y - m) for x, y in zip(t, v)) / n
        out["a_slope"] = cov / vt if vt > 0 else NAN
    else:
        out["a_slope"] = NAN
    if n >= 4 and var > 1e-18:
        m = out["a_mean"]
        prods = [(b - m) * (a - m) for a, b in zip(v[:-1], v[1:])]
        out["a_ac1"] = _mean(prods) / var
    else:
        out["a_ac1"] = NAN
    for k in (1, 2, 4):
        out["a_d%d" % k] = abs(v[-1] - v[-1 - k]) if n > k else NAN
        pairs = [abs(v[i] - v[i - k]) for i in range(k, n)]
        out["a_D%d" % k] = _mean(pairs) if pairs else NAN
    return out


class LocalDescriptor(object):
    """Device-side scenario-B descriptor: 60 s window statistics + D(tau) curves (60 s, 120 s)."""

    def __init__(self, sample_s=0.25):
        self.sample_s = sample_s
        self.buf60 = collections.deque(maxlen=int(round(60 / sample_s)))
        self.d60 = DTracker(window_s=60, sample_s=sample_s)
        self.d120 = DTracker(window_s=120, sample_s=sample_s)

    def update(self, t, u):
        self.buf60.append((t, u))
        self.d60.update(u)
        self.d120.update(u)

    def snapshot(self):
        xs = [u for _, u in self.buf60]
        ts = [t for t, _ in self.buf60]
        n = len(xs)
        out = dict(b60_n=float(n))
        if n == 0:
            return out
        m = _mean(xs)
        var = max(sum(x * x for x in xs) / n - m * m, 0.0)
        out.update(b60_mean=m, b60_std=math.sqrt(var), b60_center=xs[-1] - m)
        tm = _mean(ts)
        den = sum((x - tm) ** 2 for x in ts)
        out["b60_slope"] = sum((x - tm) * (y - m) for x, y in zip(ts, xs)) / den if den > 1e-9 else NAN
        for k, name in ((1, "b60_ac1"), (4, "b60_ac4")):
            pairs = n - k
            if pairs >= 8 and var > 1e-9:
                cov = sum(xs[i] * xs[i - k] for i in range(k, n)) / pairs - m * m
                out[name] = cov / var
            else:
                out[name] = NAN
        for lag, v in zip(LAGS_S, self.d60.snapshot()):
            out["b60_D%g" % lag] = NAN if v is None else v
        for lag, v in zip(LAGS_S, self.d120.snapshot()):
            out["b120_D%g" % lag] = NAN if v is None else v
        return out

    def message(self, quantize=True):
        """Compact JSON-able descriptor carried in the telemetry message."""
        s = self.snapshot()
        q = (lambda x: None if x != x else round(x * 2) / 2.0) if quantize else (lambda x: None if x != x else x)
        return dict(d120=[q(s.get("b120_D%g" % l, NAN)) for l in LAGS_S],
                    d60=[q(s.get("b60_D%g" % l, NAN)) for l in LAGS_S],
                    std=s.get("b60_std"), center=s.get("b60_center"), slope=s.get("b60_slope"),
                    ac1=s.get("b60_ac1"), ac4=s.get("b60_ac4"), mean=s.get("b60_mean"))


def descriptor_to_features(desc):
    """Inverse of LocalDescriptor.message for the orchestrator side."""
    out = {}
    if not desc:
        return out
    for key, prefix in (("d120", "b120_D"), ("d60", "b60_D")):
        for lag, v in zip(LAGS_S, desc.get(key) or []):
            out["%s%g" % (prefix, lag)] = NAN if v is None else float(v)
    for k in ("std", "center", "slope", "ac1", "ac4", "mean"):
        v = desc.get(k)
        out["b60_" + k] = NAN if v is None else float(v)
    return out
