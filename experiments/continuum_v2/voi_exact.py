"""Exact (enumerated Markov chain) check of the value-of-information / value-of-prediction / decision-cost
decomposition (CONTINUUM_V2_DSTAR_THEORY.md §13).  No simulation noise; single-threaded numpy.

World: two FIFO single-slot sites, discrete time (tick = 25 ms).  Site state = tuple of residual job sizes
(head first), at most QMAX jobs; per tick the head loses 1 unit; with prob p_a a job arrives, size SMALL or LARGE
(prob 1/2) - so the job COUNT does not determine the WORK.  Sites differ in arrival rate and in RTT.
A new request of size S0 sent to site a costs J = g(rtt_a + W_a + S0) with W_a the work in the system at use,
g(e) = e + w * max(0, e - D).
Information at the decision: I0 = (count_A, count_B) (conventional telemetry), I1 = (work_A, work_B) plus counts
(remaining-work telemetry), Ifull = full state; observed ell ticks before the use.
Bayes value B(I, ell) = E[min_a E[J_a | I_{t-ell}]].  Rules (plug-in, no Bayes): h_count = count x mean size,
r_work = reported work, both not corrected for age; r_work_drift = work - ell + inflow*ell.
"""
import itertools
import json
import os
import sys

os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
import numpy as np  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
QMAX, SMALL, LARGE = 4, 1, 6
S0 = 2


def states():
    out = [()]
    for n in range(1, QMAX + 1):
        for head in range(1, LARGE + 1):
            for rest in itertools.product((SMALL, LARGE), repeat=n - 1):
                out.append((head,) + rest)
    return out


ST = states()
IDX = {s: i for i, s in enumerate(ST)}


def step_matrix(p):
    P = np.zeros((len(ST), len(ST)))
    for s, i in IDX.items():
        s1 = s
        if s1:                                  # service
            h = s1[0] - 1
            s1 = ((h,) + s1[1:]) if h > 0 else s1[1:]
        outs = [(s1, 1 - p)]
        for size in (SMALL, LARGE):             # arrival (dropped if full: finite buffer)
            outs.append(((s1 + (size,)) if len(s1) < QMAX else s1, p / 2))
        for t, q in outs:
            P[i, IDX[t]] += q
    return P


def stationary(P):
    w, v = np.linalg.eig(P.T)
    x = np.real(v[:, np.argmin(abs(w - 1))])
    return x / x.sum()


def work(s):
    return sum(s)


class Site(object):
    def __init__(self, p, rtt):
        self.P, self.rtt = step_matrix(p), rtt
        self.pi = stationary(self.P)
        self.p = p
        self.W = np.array([work(s) for s in ST], float)
        self.N = np.array([len(s) for s in ST], float)

    def cost_vec(self, wpen, D):
        e = self.rtt + self.W + S0
        return e + wpen * np.maximum(0, e - D)


def obs_partition(kind):
    key = {"count": lambda s: len(s), "work": lambda s: (len(s), work(s)), "full": lambda s: s}[kind]
    groups = {}
    for s, i in IDX.items():
        groups.setdefault(key(s), []).append(i)
    return list(groups.values())


def bayes(sites, kind, ell, wpen, D):
    """B(I_kind, ell) exactly: sum over observation pairs of P(y) * min_a E[J_a | y]."""
    parts = obs_partition(kind)
    cond = []
    for site in sites:
        Pl = np.linalg.matrix_power(site.P, ell)
        c = Pl @ site.cost_vec(wpen, D)          # E[J | state ell ticks before]
        rows = []
        for g in parts:
            m = site.pi[g].sum()
            rows.append((m, float(site.pi[g] @ c[g] / m) if m > 0 else 0.0))
        cond.append(rows)
    tot = 0.0
    for (ma, ca), (mb, cb) in itertools.product(*cond):
        tot += ma * mb * min(ca, cb)
    return tot


def plugin(sites, est, ell, wpen, D):
    """E[J] of the rule choosing argmin_a g(rtt_a + est_a(state_{t-ell}) + S0) (ties -> site 0)."""
    A, B = sites
    PA, PB = np.linalg.matrix_power(A.P, ell), np.linalg.matrix_power(B.P, ell)
    cA, cB = PA @ A.cost_vec(wpen, D), PB @ B.cost_vec(wpen, D)

    def g(e):
        return e + wpen * max(0.0, e - D)
    sA = np.array([g(A.rtt + est(A, s, ell) + S0) for s in ST])
    sB = np.array([g(B.rtt + est(B, s, ell) + S0) for s in ST])
    choose_A = sA[:, None] <= sB[None, :]
    val = np.where(choose_A, cA[:, None], cB[None, :])
    return float(A.pi @ val @ B.pi)


def oracle(sites, wpen, D):
    A, B = sites
    cA, cB = A.cost_vec(wpen, D), B.cost_vec(wpen, D)
    return float(A.pi @ np.minimum(cA[:, None], cB[None, :]) @ B.pi)


def run(pA=0.22, pB=0.12, rttA=1, rttB=5, wpen=1.0, D=14, ells=(0, 1, 2, 4, 8, 16, 32)):
    sites = (Site(pA, rttA), Site(pB, rttB))
    mean_size = (SMALL + LARGE) / 2.0
    est = {"count": lambda site, s, ell: len(s) * mean_size,
           "work": lambda site, s, ell: float(work(s)),
           "work_drift": lambda site, s, ell: max(0.0, work(s) - ell) + site.p * mean_size * ell}
    O = oracle(sites, wpen, D)
    const = min(plugin(sites, lambda site, s, ell, a=a: 0.0 if site is sites[a] else 1e9, 0, wpen, D) for a in (0, 1))
    rows = []
    for ell in ells:
        b0, b1, bf = (bayes(sites, k, ell, wpen, D) for k in ("count", "work", "full"))
        r = {k: plugin(sites, f, ell, wpen, D) for k, f in est.items()}
        rows.append(dict(ell=ell, B_count=b0, B_work=b1, B_full=bf, J_count=r["count"], J_work=r["work"],
                         J_work_drift=r["work_drift"], VoI_work_vs_count=b0 - b1, P_count=r["count"] - b0,
                         P_work=r["work"] - b1, P_work_drift=r["work_drift"] - b1,
                         plugin_contrast=r["count"] - r["work"]))
    base = rows[0]
    checks = []
    for x in rows:
        # monotonicity of information: B_full <= B_work <= B_count and aging: B(ell) nondecreasing
        checks.append(x["B_full"] <= x["B_work"] + 1e-9 <= x["B_count"] + 2e-9)
        # identity: plugin contrast = VoI + (P_count - P_work)
        checks.append(abs(x["plugin_contrast"] - (x["VoI_work_vs_count"] + x["P_count"] - x["P_work"])) < 1e-9)
    for a, b in zip(rows, rows[1:]):
        for k in ("B_count", "B_work", "B_full"):
            checks.append(b[k] >= a[k] - 1e-9)
    # benefit condition with a blocking decision of latency d (ticks) for the work-telemetry decider,
    # baseline: count rule immediate.  gain(d) = E[J_count(0)] - E[J_work(d)] - d
    gain = []
    for x in rows:
        g = base["J_count"] - x["J_work"] - x["ell"]
        gain.append(dict(d=x["ell"], gain_blocking=g, upper_bound=base["J_count"] - base["B_work"] - x["ell"]))
        checks.append(g <= base["J_count"] - base["B_work"] - x["ell"] + 1e-9)
    return dict(params=dict(pA=pA, pB=pB, rttA=rttA, rttB=rttB, w=wpen, D=D, tick_ms=25, small=SMALL, large=LARGE,
                            S0=S0, qmax=QMAX, n_states=len(ST)),
                oracle=O, best_constant=const, rows=rows, blocking_gain=gain, all_checks_pass=all(checks),
                n_checks=len(checks))


def main():
    out = dict(linear=run(wpen=0.0), penalty=run(wpen=1.0), load_swap=run(pA=0.12, pB=0.22))
    path = os.path.join(ROOT, "analysis/continuum_v2/voi_exact.json")
    with open(path, "w") as f:
        json.dump(out, f, indent=1)
    for k, v in out.items():
        print("==", k, "O=%.3f const=%.3f checks=%s/%d" % (v["oracle"], v["best_constant"], v["all_checks_pass"],
                                                           v["n_checks"]))
        for x in v["rows"]:
            print("  ell=%2d B0=%.3f B1=%.3f Bf=%.3f | Jc=%.3f Jw=%.3f Jwd=%.3f | VoI=%.3f Pc=%.3f Pw=%.3f Pwd=%.3f" % (
                x["ell"], x["B_count"], x["B_work"], x["B_full"], x["J_count"], x["J_work"], x["J_work_drift"],
                x["VoI_work_vs_count"], x["P_count"], x["P_work"], x["P_work_drift"]))


if __name__ == "__main__":
    main()
