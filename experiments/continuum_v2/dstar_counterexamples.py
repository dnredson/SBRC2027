"""Exact (non-Monte-Carlo) checks of the d* bound and of its generalisation.  Companion of
reports/CONTINUUM_V2_DSTAR_THEORY.md.  Run with the project .venv (numpy, scipy).

Model: two FIFO sites, each an M/M/1 queue truncated at N (background traffic), observed state
x = (x1, x2).  A request dispatched to site a in state x completes, in expectation, in
c_a(x) = rtt_a + (x_a + 1) / mu_a   (memoryless service; the request waits for x_a jobs + its own).
Objective g(e) = e + w * max(0, e - D) unless stated.  Every expectation is computed exactly with
matrix exponentials of the generator; the only numerics are expm and a bisection for d*.

  J*(d)  = E_nu[ min_a g(d + c_a(X_d)) ]          (clairvoyant Oracle that dispatches after d)
  phi(x) = min_a g(c_a(x))                         (so J*(0) = E_nu[phi(X_0)])
  R_h    = E[J_h] - J*(0)                          (immediate heuristic h)
  identity (I): J*(d) - J*(0) = d + Gamma(d) - Delta(d),
     Gamma(d) = E[min_a g(d + c_a(X_d)) - phi(X_d)] - d   (>= 0 when g(e+d) - g(e) >= d, A3)
     Delta(d) = E[phi(X_0)] - E[phi(X_d)]                  (= 0 when the law of X_d equals that of X_0, A2)
  d* = R_h + Delta(d*) - Gamma(d*)  (the latency at which the delayed Oracle ties with h)

Writes analysis/continuum_v2/dstar_theory.json.
"""
import json
import math
import os
import sys

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):   # never compete with other work
    os.environ.setdefault(_v, "1")
import numpy as np  # noqa: E402
from scipy.linalg import expm

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)

N = 25


class Model(object):
    def __init__(self, lam, mu, rtt, N=N):
        self.lam, self.mu, self.rtt, self.N = lam, mu, rtt, N
        self.states = [(i, j) for i in range(N + 1) for j in range(N + 1)]
        self.idx = {s: k for k, s in enumerate(self.states)}
        self.Q = self.generator(lam)

    def generator(self, lam):
        n = len(self.states)
        Q = np.zeros((n, n))
        for (i, j), k in self.idx.items():
            for a, (x, y) in enumerate(((i + 1, j), (i, j + 1))):
                if max(x, y) <= self.N:
                    Q[k, self.idx[(x, y)]] += lam[a]
            if i > 0:
                Q[k, self.idx[(i - 1, j)]] += self.mu[0]
            if j > 0:
                Q[k, self.idx[(i, j - 1)]] += self.mu[1]
            Q[k, k] = -Q[k].sum()
        return Q

    def stationary(self):
        A = np.vstack([self.Q.T, np.ones(len(self.states))])
        b = np.zeros(len(self.states) + 1)
        b[-1] = 1
        return np.linalg.lstsq(A, b, rcond=None)[0].clip(min=0)

    def c(self, a):
        return np.array([self.rtt[a] + (s[a] + 1) / self.mu[a] for s in self.states])

    def P(self, t, Q=None):
        return expm((self.Q if Q is None else Q) * t)

    def Pf(self, t, f, Q=None):
        """P(t) f.  The stationary generator is reversible (product of birth-death chains), hence
        diagonalisable with real spectrum: cached eigendecomposition.  Other generators: expm."""
        if Q is not None:
            return expm(Q * t) @ f
        if not hasattr(self, "_eig"):
            w, V = np.linalg.eig(self.Q)
            self._eig = (w.real, V.real, np.linalg.inv(V.real))
        w, V, Vi = self._eig
        return V @ (np.exp(w * t) * (Vi @ f))


def g_lin(w, D):
    return lambda e: e + w * np.maximum(0.0, e - D)


def Jstar(m, nu, d, g, Qafter=None):
    f = np.minimum(g(d + m.c(0)), g(d + m.c(1)))
    return float(nu @ m.Pf(d, f, Qafter))


def phi_mean(m, nu, d, g, Qafter=None):
    f = np.minimum(g(m.c(0)), g(m.c(1)))
    return float(nu @ m.Pf(d, f, Qafter))


def heuristic_J(m, nu, tau, g, pi):
    """h = last value with report age tau: chooses argmin g(c_a(Z)) at Z = X_{-tau}.
    Joint law of (Z, X_0): pi(z) P_tau(z, x) nu(x)/pi(x)  (selection on X_0 from the stationary path)."""
    m.Pf(0.0, np.zeros(len(m.states)))                       # ensure the eigendecomposition is cached
    w, V, Vi = m._eig
    Pt = (V * np.exp(w * tau)) @ Vi
    ch = (g(m.c(1)) < g(m.c(0))).astype(int)               # choice as a function of the observed z
    cost = np.vstack([g(m.c(0)), g(m.c(1))])                # cost[a, x]
    joint = pi[:, None] * Pt                                 # pi(z) P(z, x)
    w = np.where(pi > 0, nu / np.where(pi > 0, pi, 1), 0.0)
    joint = joint * w[None, :]
    return float(sum(joint[z] @ cost[ch[z]] for z in range(len(pi))))


def dstar(m, nu, Jh, g, Qafter=None, hi=5.0):
    if Jstar(m, nu, 0.0, g, Qafter) >= Jh:
        return 0.0
    lo, top = 0.0, hi
    if Jstar(m, nu, top, g, Qafter) < Jh:
        return float("inf")
    for _ in range(40):
        mid = (lo + top) / 2
        if Jstar(m, nu, mid, g, Qafter) < Jh:
            lo = mid
        else:
            top = mid
    return (lo + top) / 2


def terms(m, nu, d, g, Qafter=None):
    j0, jd = Jstar(m, nu, 0.0, g, Qafter), Jstar(m, nu, d, g, Qafter)
    p0, pd = phi_mean(m, nu, 0.0, g, Qafter), phi_mean(m, nu, d, g, Qafter)
    return dict(increase=jd - j0, gamma=jd - pd - d, delta=p0 - pd)


def kappa_plus(m, nu, g, dmax, Qafter=None, steps=60):
    """sup over s in [0, dmax] of max(0, -d/ds E[phi(X_s)]) by finite differences on a fine grid."""
    ts = np.linspace(0, dmax, steps + 1)
    vals = [phi_mean(m, nu, t, g, Qafter) for t in ts]
    return max(0.0, max(-(b - a) / (ts[1] - ts[0]) for a, b in zip(vals, vals[1:])))


def pointwise_share(m, nu, d, g, Qafter=None):
    """Probability that the delayed Oracle pays LESS than d for waiting:  J*(d | x) < phi(x) + d  (per request)."""
    f = np.minimum(g(d + m.c(0)), g(d + m.c(1)))
    cond = m.Pf(d, f, Qafter)                                  # E[ min_a g(d + c_a(X_d)) | X_0 = x ]
    phi0 = np.minimum(g(m.c(0)), g(m.c(1)))
    return float(nu @ (cond < phi0 + d - 1e-12))


def case(name, m, nu, g, tau, pi, Qafter=None, note=""):
    Jh = heuristic_J(m, nu, tau, g, pi)
    J0 = Jstar(m, nu, 0.0, g, Qafter)
    R = Jh - J0
    ds = dstar(m, nu, Jh, g, Qafter)
    out = dict(case=name, note=note, R_h_s=R, dstar_s=ds, bound_holds=bool(ds <= R + 1e-9),
               ratio=None if R <= 0 else ds / R)
    if math.isfinite(ds):
        out["at_dstar"] = terms(m, nu, ds, g, Qafter)
        k = kappa_plus(m, nu, g, max(ds, 1e-6), Qafter)
        out["kappa_plus"] = k
        out["drift_bound_s"] = None if k >= 1 else R / (1 - k)
        out["drift_bound_holds"] = None if k >= 1 else bool(ds <= R / (1 - k) + 1e-9)
        out["pointwise_share_below_d"] = pointwise_share(m, nu, ds, g, Qafter)
    return out


def latency_correlated(m, pi, g, tau, hard, d_lo, d_hi):
    """C2: stationary arrivals (A2 holds for any FIXED d) but the decider's latency depends on X_0."""
    def EJ(dvec_lo, dvec_hi):
        f_lo = np.minimum(g(dvec_lo + m.c(0)), g(dvec_lo + m.c(1)))
        f_hi = np.minimum(g(dvec_hi + m.c(0)), g(dvec_hi + m.c(1)))
        u_lo, u_hi = m.Pf(dvec_lo, f_lo), m.Pf(dvec_hi, f_hi)
        return float(pi @ np.where(hard, u_hi, u_lo))

    def Ephi(dl, dh):
        f = np.minimum(g(m.c(0)), g(m.c(1)))
        return float(pi @ np.where(hard, m.Pf(dh, f), m.Pf(dl, f)))
    J0 = Jstar(m, pi, 0.0, g)
    ED = float(pi @ np.where(hard, d_hi, d_lo))
    inc = EJ(d_lo, d_hi) - J0
    delta = J0 - Ephi(d_lo, d_hi)          # (with g of slope 1 everywhere relevant, J*(0) = E phi(X_0))
    # control: same latencies assigned at random (independent of X_0), same E[D]
    p_hard = float(pi @ hard)
    inc_ind = p_hard * (Jstar(m, pi, d_hi, g) - J0) + (1 - p_hard) * (Jstar(m, pi, d_lo, g) - J0)
    return dict(case="C2 latency correlated with difficulty", E_D_s=ED, increase=inc, delta=delta,
                increase_if_independent=inc_ind, increase_minus_ED=inc - ED, p_hard=p_hard,
                note="hard = congested states (x1 + x2 >= k): the decider thinks longer exactly where queues regress to the mean")


def bench_decomposition():
    """Gamma/Delta on the synthetic snapshot benchmark (selected at t0) - explains the d* violations there."""
    from freshbind.continuum import snapshot as S
    with open(os.path.join(ROOT, "data/continuum_v2/snapshots/bench.json")) as f:
        snaps = json.load(f)["snapshots"]
    out = {}
    for klass in ("low", "medium", "all"):
        sel = [s for s in snaps if klass == "all" or s["klass"] == klass]
        phi0 = np.mean([min(S.score(s, x["label"])["objective"] for x in s["sites"]) for s in sel])
        rows = {}
        for d in (25.0, 50.0, 100.0, 250.0, 500.0, 1000.0):
            jd = np.mean([min(S.score(s, x["label"], d)["objective"] for x in s["sites"]) for s in sel])
            phid = []
            for s in sel:
                best = None
                for x in s["sites"]:
                    cpu, q = S.hidden_at(x, d / 1e3)
                    v = S.objective(S.site_profile(x), s["klass"], cpu, q, s["deadline_ms"])
                    best = v if best is None else min(best, v)
                phid.append(best)
            phid = float(np.mean(phid))
            rows[d] = dict(increase=float(jd - phi0), gamma=float(jd - phid - d), delta=float(phi0 - phid))
        out[klass] = rows
    return out


def main():
    res = dict(N=N, method="exact matrix exponentials (scipy.linalg.expm); bisection for d*", cases=[])
    g1 = g_lin(1.0, 10.0)            # deadline far: slope 1 (Gamma = 0)
    # sites: site 0 'near/slow', site 1 'far/fast'; times in seconds
    base = Model(lam=(6.0, 20.0), mu=(10.0, 40.0), rtt=(0.005, 0.090))
    pi = base.stationary()
    tau = 0.5
    res["cases"].append(case("C0 stationary (PASTA), slope 1", base, pi, g1, tau, pi,
                             note="A1-A3 hold: the bound must hold"))
    # C1: requests that arrive (or are selected) in congested states
    tot = np.array([s[0] + s[1] for s in base.states])
    for k in (6, 10):
        sel = pi * (tot >= k)
        nu = sel / sel.sum()
        res["cases"].append(case("C1 selection on congestion (x1+x2>=%d)" % k, base, nu, g1, tau, pi,
                                 note="A2 fails: E[phi(X_d)] < E[phi(X_0)] (regression to the mean)"))
    # C3: non-linear objectives violating A3
    res["cases"].append(case("C3a saturating cost g=min(e, 0.15 s)", base, pi, lambda e: np.minimum(e, 0.15), tau, pi,
                             note="slope 0 beyond the cap: a doomed request pays nothing for waiting"))
    res["cases"].append(case("C3b deadline-miss only g=1{e>0.2 s}", base, pi, lambda e: (e > 0.2).astype(float), tau, pi,
                             note="J in miss units: waiting is free while the slack lasts; R and d* not commensurable"))
    # C4: steep deadline penalty (A3 holds strictly) -> strict inequality
    res["cases"].append(case("C4 deadline penalty w=20, D=0.15 s", base, pi, g_lin(20.0, 0.15), tau, pi,
                             note="Gamma > 0: d* strictly below R"))
    # C5: arrivals stop right after the request (end of a burst; or the decider's own stream paused)
    Q0 = base.generator((0.0, 0.0))
    res["cases"].append(case("C5 background stops after t0 (drain)", base, pi, g1, tau, pi, Qafter=Q0,
                             note="favourable drift (kappa+ > 0): waiting is partly free; d* > R but d* <= R/(1-kappa+)"))
    # C2
    hard = (tot >= 6).astype(float)
    res["cases"].append(latency_correlated(base, pi, g1, tau, hard, 0.05, 0.5))
    # opportunity cost: inference co-located on site 1 slows it while deciding (mu1 halved during D)
    slow = Model(lam=(6.0, 20.0), mu=(10.0, 20.0), rtt=(0.005, 0.090))
    d = 0.05
    j_int = float(pi @ slow.Pf(d, np.minimum(g1(d + base.c(0)), g1(d + base.c(1)))))
    res["cases"].append(dict(case="C6 opportunity cost: co-located inference halves mu_1 during d=50 ms",
                             Jstar_no_interference=Jstar(base, pi, d, g1), Jstar_with_interference=j_int,
                             note="the decider can only be worse than J*(d): the bound tightens"))
    # pointwise vs expectation under C0
    res["pointwise_C0"] = {str(dd): pointwise_share(base, pi, dd, g1) for dd in (0.01, 0.05, 0.1, 0.25)}
    res["bench_decomposition_ms"] = bench_decomposition()
    path = os.path.join(ROOT, "analysis/continuum_v2/dstar_theory.json")
    with open(path, "w") as f:
        json.dump(res, f, indent=1, sort_keys=True)
    for c in res["cases"]:
        print(json.dumps(c, sort_keys=True, default=float))
    print("pointwise C0:", res["pointwise_C0"])
    for k, v in res["bench_decomposition_ms"].items():
        print("bench", k, {d: {x: round(y, 2) for x, y in r.items()} for d, r in v.items()})


if __name__ == "__main__":
    main()
