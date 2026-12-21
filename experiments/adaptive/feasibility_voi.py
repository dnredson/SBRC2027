"""Exploratory feasibility of selective telemetry refresh (value of information), offline.

Uses E0.5 development rows with E0.6a LOSO out-of-fold estimates (already analysed data:
exploratory only, used to size the ADAPTIVE_BINDING_PROPOSAL, never as evidence).
Completion time of a request on node i:  T_i = probe_ms * [refreshed] + w * c(U_i),
c = decision_rule v2 cost on [0,100], w = isolated service time (ms).
Mechanisms per decision instance (k nodes, same monitoring interval):
  immediate          argmin score(last, r_TE-B)                       (no probe)
  cpu_unc            argmin score(cpu_hat, r_TE-B)                    (no probe)
  always_refresh     probe all k nodes (parallel, one RTT), then argmin true c(U)
  selective(g)       probe the 2 best candidates iff VoI*w > g*probe_ms, else immediate;
                     VoI = min_j E[c(U_j)] - E[min_j c(U_j)] over the top-2 (independent Laplace beliefs)
  oracle             argmin true c(U), no probe cost (unattainable reference)
Refreshing is assumed to return the current value exactly after probe_ms.
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from freshbind.decision_rule import cost_np, score_np  # noqa: E402

Z = np.linspace(-8, 8, 41)
WZ = np.exp(-np.abs(Z))
WZ /= WZ.sum()


def voi_top2(c1, r1, c2, r2):
    """min(E c1, E c2) - E[min(c1, c2)] with independent Laplace beliefs (41 x 41 grid)."""
    u1 = c1[:, None] + r1[:, None] * Z[None, :]
    u2 = c2[:, None] + r2[:, None] * Z[None, :]
    k1, k2 = cost_np(u1), cost_np(u2)
    e1, e2 = (k1 * WZ).sum(1), (k2 * WZ).sum(1)
    emin = (np.minimum(k1[:, :, None], k2[:, None, :]) * WZ[None, :, None] * WZ[None, None, :]).sum((1, 2))
    return np.minimum(e1, e2) - emin


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dev", default="results/e06a/dev.npz")
    ap.add_argument("--oof", default="results/e06a/eval/loso.npz")
    ap.add_argument("--out", default="analysis/adaptive/feasibility_voi.json")
    ap.add_argument("--k", type=int, default=3)
    ap.add_argument("--n", type=int, default=20000)
    ap.add_argument("--work-ms", type=float, default=16.0, help="isolated service time (low demand, Pi-like)")
    ap.add_argument("--probe-ms", type=float, default=5.0, help="probe round trip incl. agent reply")
    a = ap.parse_args()
    d, o = dict(np.load(a.dev)), dict(np.load(a.oof))
    e05 = np.flatnonzero(d["dataset"] == "e05")
    sched = np.array(["%s|%s|%s" % x for x in zip(d["profile"], d["level"], d["seed"])])
    rng = np.random.default_rng(42)
    true_c = cost_np(np.clip(d["cpu_dec"], 0, 100))
    r_teb, cpu_hat = o["risk_te_B"], o["cpu_gb_v1B_rel"]
    out = {}
    for T in (5, 15, 30):
        pool = e05[d["period_s"][e05] == T]
        P = []
        while len(P) < a.n:
            c = rng.choice(pool, a.k)
            if len(set(d["run"][c])) == a.k and len(set(sched[c])) == a.k:
                P.append(c)
        P = np.array(P)
        tc = true_c[P]
        idx = np.arange(len(P))
        last = d["last_cpu"][P]
        s_imm = score_np(last, r_teb[P])
        s_cu = score_np(cpu_hat[P], r_teb[P])
        res = {"oracle": float(a.work_ms * tc.min(1).mean())}
        res["immediate_unc_te_b"] = float(a.work_ms * tc[idx, s_imm.argmin(1)].mean())
        res["cpu_unc_te_b"] = float(a.work_ms * tc[idx, s_cu.argmin(1)].mean())
        res["last_value"] = float(a.work_ms * tc[idx, cost_np(last).argmin(1)].mean())
        res["always_refresh"] = float(a.probe_ms + a.work_ms * tc.min(1).mean())
        order = np.argsort(s_imm, 1)
        b1, b2 = order[:, 0], order[:, 1]
        voi = voi_top2(last[idx, b1], r_teb[P][idx, b1], last[idx, b2], r_teb[P][idx, b2])
        for g in (0.5, 1.0, 2.0):
            probe = voi * a.work_ms > g * a.probe_ms
            pick_refresh = np.where(tc[idx, b1] <= tc[idx, b2], b1, b2)
            choice = np.where(probe, pick_refresh, b1)
            t = a.work_ms * tc[idx, choice] + a.probe_ms * probe
            res["selective_g%.1f" % g] = float(t.mean())
            res["selective_g%.1f_probe_rate" % g] = float(probe.mean())
        out[T] = res
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(dict(settings=vars(a), mean_completion_ms=out), indent=1))
    for T, r in out.items():
        print("T=%2ds " % T + "  ".join("%s=%.1f" % (k, v) if "rate" not in k else "%s=%.0f%%" % (k, 100 * v)
                                        for k, v in r.items()))


if __name__ == "__main__":
    main()
