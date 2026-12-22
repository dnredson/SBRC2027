"""Phase-2 checks for reports/CONTINUUM_V2_DSTAR_THEORY.md §8-§12.  Exact arithmetic / matrix exponentials.
Run with the project .venv:  .venv/bin/python experiments/continuum_v2/dstar_revision_checks.py
Writes analysis/continuum_v2/dstar_revision.json.
"""
import json
import os
import sys

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")
import numpy as np  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
from experiments.continuum_v2.dstar_counterexamples import Model, g_lin  # noqa: E402


def g(e, D=100.0, w=1.0):
    return e + w * max(0.0, e - D)


def equality_gamma_delta():
    """Review example: one site, deterministic, best service 120 - 0.5 d, deadline 100, w = 1."""
    c = lambda d: 120.0 - 0.5 * d            # noqa: E731  completion from dispatch, state at time d
    J0 = g(c(0))
    rows = {}
    for d in (5.0, 10.0, 20.0):
        Jd = g(d + c(d))
        phid = g(c(d))
        rows[d] = dict(Jstar=Jd, increase=Jd - J0, gamma=Jd - phid - d, delta=J0 - phid)
    Jh = g(125.0)
    return dict(J0=J0, Jh=Jh, R_h=Jh - J0, rows=rows,
                dstar=10.0 if abs(g(10 + c(10)) - Jh) < 1e-12 else None,
                note="Gamma = Delta = 10 at d* = R_h = 10: equality without A2")


def kappa_with_penalty():
    """c(X_s) = 120 - s (FIFO drain, no arrivals), deadline 100, w = 1: phi drops at rate 1 + w = 2,
    while d + c(X_d) is constant (= 120) so J*(d) is flat (waiting free)."""
    rows = [(s, g(120.0 - s), g(s + 120.0 - s)) for s in (0.0, 1.0, 10.0, 20.0)]
    return dict(rows=[dict(s=s, phi=p, Jstar=j) for s, p, j in rows],
                phi_slope=(rows[0][1] - rows[1][1]) / 1.0,
                note="kappa+ = 2 > 1 although c drops at rate 1: the bound kappa+<=1 needs w = 0")


def nonmonotone_dstar():
    """Service time depends on state: contention ends at s = 50 ms (service 200 -> 60 ms).
    J*(d) = g(d + c(d)) with c(d) = 200 for d < 50, 60 otherwise; deadline 1000 (slope 1)."""
    gg = lambda e: g(e, D=1000.0)            # noqa: E731
    c = lambda d: 200.0 if d < 50 else 60.0  # noqa: E731
    Jh = 230.0
    grid = np.arange(0.0, 300.0, 0.5)
    J = np.array([gg(d + c(d)) for d in grid])
    above = J >= Jh
    crossings = [float(grid[k]) for k in range(1, len(grid)) if above[k] != above[k - 1]]
    return dict(J0=gg(c(0)), Jh=Jh, R_h=Jh - gg(c(0)), first_crossing=float(grid[np.argmax(above)]),
                crossings=crossings, note="J* not monotone; several crossings; first crossing 30 <= R_h = 30 "
                "but the oracle drops below E[J_h] again at d = 50 (waiting 50 ms beats h)")


def predictive_hierarchy():
    """Exact, two M/M/1 sites (dstar_counterexamples base model).  Immediate heuristic h: last value with
    telemetry age tau.  Anticipated rules with decision age l (decided on the TRUE state at t - l):
      stale winner  argmin_a g(c_a(X_{t-l}))
      Bayes         argmin_a E[g(c_a(X_t)) | X_{t-l}]      (optimal for any sigma(X_{t-l})-measurable rule)
    plus O_inst = E[min_a g(c_a(X_t))].  Fundamental horizon l** = inf{l : J_Bayes(l) >= E[J_h]}."""
    m = Model(lam=(6.0, 20.0), mu=(10.0, 40.0), rtt=(0.005, 0.090))
    pi = m.stationary()
    gl = g_lin(1.0, 10.0)
    cost = np.vstack([gl(m.c(0)), gl(m.c(1))])               # cost[a, x]
    o_inst = float(pi @ cost.min(axis=0))
    m.Pf(0.0, np.zeros(len(m.states)))
    w, V, Vi = m._eig

    def P(t):
        return (V * np.exp(w * t)) @ Vi

    def stale(l):
        ch = cost.argmin(axis=0)                              # choice from the state at t - l
        PC = P(l) @ cost.T                                    # E[cost_a(X_t) | X_{t-l} = z]
        return float(pi @ PC[np.arange(len(pi)), ch])

    def bayes(l):
        return float(pi @ (P(l) @ cost.T).min(axis=1))

    out = dict(O_inst=o_inst, rows=[])
    for tau in (0.25, 0.5, 1.0):
        Jh = stale(tau)                                       # last value with age tau, decided now
        row = dict(tau=tau, J_h=Jh, R_h=Jh - o_inst, curve=[])
        for l in (0.0, 0.05, 0.1, 0.25, 0.5, 0.75, 1.0, 1.5, 2.0):
            row["curve"].append(dict(l=l, stale=stale(l), bayes=bayes(l)))
        lo, hi = 0.0, 10.0
        if bayes(hi) < Jh:
            row["l_star_star"] = float("inf")
        else:
            for _ in range(60):
                mid = (lo + hi) / 2
                lo, hi = (mid, hi) if bayes(mid) < Jh else (lo, mid)
            row["l_star_star"] = (lo + hi) / 2
        out["rows"].append(row)
    out["note"] = ("h = last value with telemetry age tau is itself the stale winner at age tau; the Bayes rule "
                   "with age l beats it iff l < l**; l** >= tau always (same information, better rule)")
    return out


def main():
    res = dict(equality_gamma_delta=equality_gamma_delta(), kappa_with_penalty=kappa_with_penalty(),
               nonmonotone_dstar=nonmonotone_dstar(), predictive_hierarchy=predictive_hierarchy())
    with open(os.path.join(ROOT, "analysis/continuum_v2/dstar_revision.json"), "w") as f:
        json.dump(res, f, indent=1, sort_keys=True)
    print(json.dumps(res, indent=1, sort_keys=True)[:4000])


if __name__ == "__main__":
    main()
