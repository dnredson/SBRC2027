"""Uncertainty-aware decision rule, version 2 (fixed 21/12/2026, BEFORE any E0.6b data).

Why v2: the v1 rule integrated cost(u) = 1/(1 - min(u,95)/100) over U ~ Laplace(center, r)
clipped to [0, 100].  Near saturation (center >= ~90 %) that expectation DECREASES as r
grows (capped cost + mass clipped at 100 %), so a busy node with uncertain telemetry looked
cheaper.  v2 uses a convex, strictly increasing extension of the M/M/1-like factor on the
whole real line and an UNCLIPPED symmetric error, which makes the score non-decreasing in
both center and r (Jensen, convex order).  The score is a heuristic risk penalty; it is NOT a
validated conditional distribution of the current utilisation.

    c(u) = 1 + u/100                 u < 0          (slope of 1/(1-x) at x = 0)
           1 / (1 - u/100)           0 <= u <= 95
           20 + 4 (u - 95)           u > 95         (slope of 1/(1-x) at x = 0.95)
    score(center, r) = E[c(center + r Z)],  Z ~ Laplace(0, 1)  (E|Z| = 1, so E|U - center| = r)

True cost of a decision (regret) uses c on the physical range [0, 100] (c(100) = 40).
Pure Python helpers for the testbed (>= 3.6) and NumPy helpers for offline analysis.
"""
import math

U_KNEE = 95.0


def cost(u):
    if u < 0:
        return 1.0 + u / 100.0
    if u <= U_KNEE:
        return 1.0 / (1.0 - u / 100.0)
    return 20.0 + 4.0 * (u - U_KNEE)


def _grid(n, half_width):
    step = 2.0 * half_width / (n - 1)
    zs = [-half_width + i * step for i in range(n)]
    ws = [math.exp(-abs(z)) for z in zs]
    s = sum(ws)
    return zs, [w / s for w in ws]


_Z41, _W41 = _grid(41, 8.0)


def score(center, r, cost_fn=cost, zs=None, ws=None):
    """E[cost_fn(center + r Z)]; r = 0 gives cost_fn(center).  Online default: 41-point rule."""
    if not r or r <= 0:
        return cost_fn(center)
    zs, ws = (zs, ws) if zs is not None else (_Z41, _W41)
    return sum(w * cost_fn(center + r * z) for z, w in zip(zs, ws))


# ----------------------------------------------------------------- NumPy (offline analysis)
def cost_np(u):
    import numpy as np
    u = np.asarray(u, dtype=float)
    mid = 1.0 / (1.0 - np.clip(u, 0, U_KNEE) / 100.0)
    return np.where(u < 0, 1.0 + u / 100.0, np.where(u > U_KNEE, 20.0 + 4.0 * (u - U_KNEE), mid))


def score_np(center, r, n=801, half_width=12.0):
    """Fine quadrature used by the confirmatory analysis."""
    import numpy as np
    z = np.linspace(-half_width, half_width, n)
    w = np.exp(-np.abs(z))
    w /= w.sum()
    center = np.asarray(center, dtype=float)
    r = np.maximum(np.asarray(r, dtype=float), 0.0)
    out = np.empty(center.shape)
    flat_c, flat_r, flat_o = center.ravel(), r.ravel(), out.ravel()
    for i in range(0, len(flat_c), 20000):
        sl = slice(i, i + 20000)
        flat_o[sl] = (cost_np(flat_c[sl, None] + flat_r[sl, None] * z[None, :]) * w[None, :]).sum(1)
    return out
