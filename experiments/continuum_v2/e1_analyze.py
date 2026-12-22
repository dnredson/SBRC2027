"""E1 analysis (protocol reports/CONTINUUM_V2_E1_PROTOCOL.md §4).  Reproducible: fixed bootstrap seed.

python3 experiments/continuum_v2/e1_analyze.py --session E1-S20261222
Writes analysis/continuum_v2/e1_<session>.json and figures under reports/figures/.
"""
import argparse
import json
import os
import random
import statistics
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
import experiments.continuum_v2.e1_sim as E  # noqa: E402

BLOCK_S, BOOT = 30.0, 2000
AGE_BINS = ((0, 0.5), (0.5, 1.0), (1.0, 2.0), (2.0, 1e9))


def load(session):
    d = os.path.join(ROOT, "data/continuum_v2/e1", session)
    out = {}
    for f in sorted(os.listdir(d)):
        if f.endswith(".json") and "-seed" in f:
            r = json.load(open(os.path.join(d, f)))
            out[(r["policy"], r["seed"])] = r
    return out, json.load(open(os.path.join(d, "meta.json")))


def mean(xs):
    xs = list(xs)
    return sum(xs) / len(xs) if xs else None


def pct(xs, q):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * (len(xs) - 1) + 0.5))] if xs else None


def blocks(recs):
    b = {}
    for r in recs:
        b.setdefault(int((r["t_req"] - E.WARMUP_S) // BLOCK_S), []).append(r)
    return b


def paired_diff_ci(R, a, b, seeds, key="J"):
    """Mean difference J(a) - J(b), block bootstrap (30 s blocks) stratified by seed, paired by block."""
    per = []
    for s in seeds:
        A, B = blocks(R[(a, s)]["records"]), blocks(R[(b, s)]["records"])
        for k in sorted(set(A) & set(B)):
            per.append((s, sum(r[key] for r in A[k]), len(A[k]), sum(r[key] for r in B[k]), len(B[k])))
    def stat(rows):
        return sum(x[1] for x in rows) / sum(x[2] for x in rows) - sum(x[3] for x in rows) / sum(x[4] for x in rows)
    est = stat(per)
    rnd = random.Random("e1-boot-%s-%s" % (a, b))
    by = {}
    for row in per:
        by.setdefault(row[0], []).append(row)
    boots = []
    for _ in range(BOOT):
        smp = []
        for s, rows in by.items():
            smp.extend(rnd.choice(rows) for _ in rows)
        boots.append(stat(smp))
    boots.sort()
    return dict(diff=est, ci95=[boots[int(0.025 * BOOT)], boots[int(0.975 * BOOT) - 1]])


def summarise(res):
    recs, calls = res["records"], res["calls"]
    out = dict(n=len(recs), J=mean(r["J"] for r in recs), e2e_p50=pct([r["e2e_ms"] for r in recs], .5),
               e2e_p95=pct([r["e2e_ms"] for r in recs], .95), miss=mean(r["miss"] for r in recs),
               regret_pointwise=mean(r["J"] - r["oracle_inst_J"] for r in recs),
               decision_ms_mean=mean(r["decision_ms"] for r in recs),
               src={k: sum(r["src"] == k for r in recs) / len(recs) for k in sorted({r["src"] for r in recs})})
    cached = [r for r in recs if r["src"].startswith("cache_")]
    if res["spec"].get("kind") == "ant":
        out["reuse"] = len(cached) / len(recs)
        out["age_at_use_p50"] = pct([r["age_at_use_s"] for r in cached], .5)
        out["validity"] = mean(r["site"] == r["oracle_at_dispatch_site"] for r in cached)
        out["validity_by_age"] = {}
        for lo, hi in AGE_BINS:
            sel = [r for r in cached if lo <= r["age_at_use_s"] < hi]
            out["validity_by_age"]["%g-%g" % (lo, hi if hi < 1e9 else float("inf"))] = dict(
                n=len(sel), valid=mean(r["site"] == r["oracle_at_dispatch_site"] for r in sel),
                regret=mean(r["J"] - r["oracle_inst_J"] for r in sel))
    if calls:
        dur = E.DURATION_S + E.WARMUP_S
        walls = [c["wall_ms"] for c in calls if c.get("wall_ms") is not None]
        out.update(llm_calls=len(calls), refresh_per_s=len(calls) / dur, llm_wall_p50=pct(walls, .5),
                   llm_wall_p95=pct(walls, .95), gpu_s_per_request=sum(walls) / 1e3 / len(recs),
                   calls_per_request=len(calls) / len(recs),
                   invalid_rate=mean(c["label"] is None for c in calls))
    return out


def dstar(R, seed, heur_J):
    pts = []
    for d in E.ORACLE_DELAYS_MS:
        k = ("O_d%d" % d, seed)
        if k in R:
            pts.append((d, mean(r["J"] for r in R[k]["records"])))
    for (d0, j0), (d1, j1) in zip(pts, pts[1:]):
        if j0 < heur_J <= j1:
            return d0 + (heur_J - j0) * (d1 - d0) / (j1 - j0), pts
    return (None if pts and pts[0][1] >= heur_J else float("inf")), pts


def theory_terms(R, seeds):
    """E[J*(d)] - E[J*(0)] = d + Gamma(d) - Delta(d)   (CONTINUUM_V2_DSTAR_THEORY.md, identity (I)).
    Gamma = E[J*(d) - phi(X_d) - d] >= 0 under A3; Delta = E[phi(X_0)] - E[phi(X_d)] = 0 under A2.
    phi(X_0) from the O_inst run, phi(X_d) from the O_d run (each its own closed-loop trajectory).
    pointwise_below_bound: share of requests, within the O_d run, with J < phi(X at arrival) + d."""
    out = {}
    for s in seeds:
        base = R[("O_inst", s)]["records"]
        phi0 = mean(r["phi_dispatch"] for r in base)
        rows = {}
        for d in E.ORACLE_DELAYS_MS:
            k = ("O_d%d" % d, s)
            if k not in R:
                continue
            rr = R[k]["records"]
            gam = mean(r["J"] - r["phi_dispatch"] - r["decision_ms"] for r in rr)
            phid = mean(r["phi_dispatch"] for r in rr)
            boots, rnd = [], random.Random("e1-delta-%d-%d" % (s, d))
            B0, Bd = blocks(base), blocks(rr)
            ks = sorted(set(B0) & set(Bd))
            for _ in range(BOOT):
                smp = [rnd.choice(ks) for _ in ks]
                a0 = [r["phi_dispatch"] for k2 in smp for r in B0[k2]]
                ad = [r["phi_dispatch"] for k2 in smp for r in Bd[k2]]
                boots.append(sum(a0) / len(a0) - sum(ad) / len(ad))
            boots.sort()
            rows[d] = dict(increase=mean(r["J"] for r in rr) - mean(r["J"] for r in base), gamma=gam,
                           delta=phi0 - phid, delta_ci95=[boots[int(.025 * BOOT)], boots[int(.975 * BOOT) - 1]],
                           pointwise_below_bound=mean(r["J"] < r["oracle_inst_J"] + d - 1e-9 for r in rr))
        out[s] = rows
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--session", default="E1-S20261222")
    a = ap.parse_args()
    R, meta = load(a.session)
    seeds = sorted({s for _, s in R})
    pols = [p for p in E.ORDER if all((p, s) in R for s in seeds)]
    out = dict(session=a.session, meta=meta, seeds=seeds, per_seed={}, pooled={}, contrasts={}, dstar={})
    for p in pols:
        out["per_seed"][p] = {s: summarise(R[(p, s)]) for s in seeds}
        allrecs = [r for s in seeds for r in R[(p, s)]["records"]]
        allcalls = [c for s in seeds for c in R[(p, s)]["calls"]]
        out["pooled"][p] = summarise(dict(records=allrecs, calls=allcalls, spec=R[(p, seeds[0])]["spec"]))
    C = [("LLM_sync", "H_imm"), ("A_LLM_ttl", "H_imm"), ("A_LLM_ctx", "H_imm"), ("A_LLM_unc", "H_imm"),
         ("A_O_ttl", "H_imm"), ("A_O_ctx", "H_imm"), ("A_O_unc", "H_imm"), ("A_H_ttl", "H_imm"),
         ("O_sync_lat", "O_inst"), ("LLM_sync", "O_sync_lat"),
         ("A_O_ttl", "O_inst"), ("A_LLM_ttl", "A_O_ttl"), ("A_O_ctx", "O_inst"), ("A_LLM_ctx", "A_O_ctx"),
         ("A_O_unc", "O_inst"), ("A_LLM_unc", "A_O_unc"),
         ("LLM_sync", "A_LLM_ttl"), ("LLM_sync", "A_LLM_ctx"), ("LLM_sync", "A_LLM_unc"),
         ("A_H_ttl", "A_LLM_ttl"), ("H_imm", "O_inst")]
    for x, y in C:
        if x in pols and y in pols:
            out["contrasts"]["%s - %s" % (x, y)] = paired_diff_ci(R, x, y, seeds)
    out["theory"] = theory_terms(R, seeds)
    for s in seeds:
        hj = out["per_seed"]["H_imm"][s]["J"]
        oj = out["per_seed"]["O_inst"][s]["J"]
        d, pts = dstar(R, s, hj)
        out["dstar"][s] = dict(R_h=hj - oj, dstar_ms=d, curve=pts, bound_holds=None if d is None else d <= hj - oj + 1e-9)
    path = os.path.join(ROOT, "analysis/continuum_v2/e1_%s.json" % a.session)
    with open(path, "w") as f:
        json.dump(out, f, indent=1, sort_keys=True, default=str)
    figures(out, a.session)
    print(json.dumps(dict(pooled={p: dict(J=round(v["J"], 2), miss=round(v["miss"], 4), reuse=v.get("reuse"),
                                          validity=v.get("validity")) for p, v in out["pooled"].items()},
                          contrasts={k: [round(v["diff"], 2), [round(x, 2) for x in v["ci95"]]]
                                     for k, v in out["contrasts"].items()},
                          dstar={s: (v["R_h"], v["dstar_ms"]) for s, v in out["dstar"].items()}), indent=1))


def figures(out, session):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print("matplotlib unavailable: figures skipped (run with the project .venv)")
        return
    fd = os.path.join(ROOT, "reports/figures")
    os.makedirs(fd, exist_ok=True)
    P = out["pooled"]
    order = [p for p in E.ORDER if p in P]
    fig, ax = plt.subplots(figsize=(7.5, 3.6))
    base = P["O_inst"]["J"]
    vals = [P[p]["J"] - base for p in order]
    ax.barh(range(len(order)), vals, color=["#7a7a7a" if not p.startswith("A_") else "#3b6ea8" for p in order])
    ax.set_yticks(range(len(order)))
    ax.set_yticklabels(order)
    ax.set_xscale("symlog", linthresh=10)
    ax.axvline(P["H_imm"]["J"] - base, color="#c0392b", lw=1, ls="--", label="H_imm")
    ax.set_xlabel("J - J(O_inst)  [ms, symlog]")
    ax.invert_yaxis()
    ax.legend(frameon=False)
    fig.tight_layout()
    fig.savefig(os.path.join(fd, "e1_regret_%s.png" % session), dpi=150)
    plt.close(fig)
    fig, ax = plt.subplots(figsize=(5.5, 3.4))
    for p in ("A_LLM_ttl", "A_LLM_ctx", "A_LLM_unc", "A_O_ttl", "A_H_ttl"):
        if p in P:
            vb = P[p]["validity_by_age"]
            xs = [k for k in vb if vb[k]["n"]]
            ax.plot(range(len(xs)), [vb[k]["valid"] for k in xs], marker="o", label=p)
            ax.set_xticks(range(len(xs)))
            ax.set_xticklabels(xs)
    ax.set_xlabel("decision age at use (s)")
    ax.set_ylabel("agreement with Oracle at dispatch")
    ax.legend(frameon=False, fontsize=7)
    fig.tight_layout()
    fig.savefig(os.path.join(fd, "e1_validity_%s.png" % session), dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    main()
