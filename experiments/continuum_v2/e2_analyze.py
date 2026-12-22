"""E2 analysis, frozen with the protocol (reports/CONTINUUM_V2_E2_PROTOCOL.md §6).  Run with the project .venv.

  .venv/bin/python experiments/continuum_v2/e2_analyze.py --session E2-S20261222
Unit of resampling: the evaluation seed (paired across policies inside a cell; RTT levels share seeds).
Cell CIs: percentile bootstrap over seeds (2000).  Pooled / profile CIs: stratified by cell, equal cell weights.
"""
import argparse
import json
import os
import random
import sys

import numpy as np

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
import experiments.continuum_v2.e2_sim as E  # noqa: E402

BOOT = 2000
OPS = ("LV", "EWMA", "PQ", "PQ0", "PC")          # operational anticipated rules
KEY_AGES = (0.25, 0.5, 1.0)
LLM_AGES = (0.5, 1.0)                            # >= a local-LLM latency (~0.35 s)


def load(session):
    base = os.path.join(ROOT, "data/continuum_v2/e2", session)
    out = {}
    for cid in sorted(os.listdir(base)):
        d = os.path.join(base, cid)
        if not os.path.isdir(d):
            continue
        out[cid] = [json.load(open(os.path.join(d, f))) for f in sorted(os.listdir(d)) if f.endswith(".json")]
    return out


def val(run, path):
    mode, key = path
    if mode == "OL":
        x = run["OL"]["rules"].get(key)
    else:
        x = run[mode].get(key)
    return None if x is None else x["J"]


def diffs(runs, a, b):
    out = []
    for r in runs:
        va, vb = val(r, a), val(r, b)
        if va is not None and vb is not None:
            out.append(va - vb)
    return out


def ci(xs, tag):
    if not xs:
        return None
    rnd = random.Random("e2-%s" % tag)
    m = sum(xs) / len(xs)
    bs = sorted(sum(rnd.choice(xs) for _ in xs) / len(xs) for _ in range(BOOT))
    return dict(diff=m, ci95=[bs[int(.025 * BOOT)], bs[int(.975 * BOOT) - 1]], n=len(xs))


def pooled(per_cell, tag):
    """Equal-weight mean over cells of per-seed differences; stratified bootstrap."""
    cells = [v for v in per_cell if v]
    if not cells:
        return None
    m = sum(sum(v) / len(v) for v in cells) / len(cells)
    rnd = random.Random("e2-pool-%s" % tag)
    bs = []
    for _ in range(BOOT):
        bs.append(sum(sum(rnd.choice(v) for _ in v) / len(v) for v in cells) / len(cells))
    bs.sort()
    return dict(diff=m, ci95=[bs[int(.025 * BOOT)], bs[int(.975 * BOOT) - 1]], cells=len(cells))


def contrasts():
    C = {}
    for r in OPS:
        for a in E.AGES:
            C["K1_OL %s@%g-BEST@0" % (r, a)] = (("OL", "%s@%g" % (r, a)), ("OL", "BEST@0"))
            if r != "LV" or True:
                C["K2_CL %s@%g-BEST@0" % (r, a)] = (("CL", "%s@%g" % (r, a)), ("CL", "BEST@0"))
    for r in ("EWMA", "PQ", "PC", "STALE"):
        for a in E.AGES[1:]:
            C["K3_aging %s@%g-%s@0" % (r, a, r)] = (("OL", "%s@%g" % (r, a)), ("OL", "%s@0" % r))
    for a in E.BAYES_AGES:
        C["F_bayes BAYES@%g-BEST@0" % a] = (("OL", "BAYES@%g" % a), ("OL", "BEST@0"))
        C["F_aging BAYES@%g-O_INST@0" % a] = (("OL", "BAYES@%g" % a), ("OL", "O_INST@0"))
        for r in OPS + ("STALE",):
            C["K4_prederr %s@%g-BAYES@%g" % (r, a, a)] = (("OL", "%s@%g" % (r, a)), ("OL", "BAYES@%g" % a))
    C["R BEST@0-O_INST@0"] = (("OL", "BEST@0"), ("OL", "O_INST@0"))
    C["M BEST@0-BAYES@0"] = (("OL", "BEST@0"), ("OL", "BAYES@0"))
    C["CONST-BEST"] = (("OL", "CONST@0"), ("OL", "BEST@0"))
    for lat in (0.05, 0.35):
        for inv in ("ttl", "ctx", "unc"):
            for dec in ("EWMA", "PC", "STALE"):
                C["K6_AU %s-%s-L%g - CL BEST@0" % (dec, inv, lat)] = (("AU", "%s-%s-L%g" % (dec, inv, lat)),
                                                                     ("CL", "BEST@0"))
            if inv != "ttl":
                for dec in ("PC", "STALE"):
                    C["K6_FS %s-%s-L%g - EWMA" % (dec, inv, lat)] = (("FS", "%s-%s-L%g" % (dec, inv, lat)),
                                                                    ("FS", "EWMA-%s-L%g" % (inv, lat)))
    return C


def feedback(runs, r, a):
    out = []
    for x in runs:
        cl = val(x, ("CL", "%s@%g" % (r, a))) - val(x, ("CL", "BEST@0"))
        ol = val(x, ("OL", "%s@%g" % (r, a))) - val(x, ("OL", "BEST@0"))
        out.append(cl - ol)
    return out


def factor_effects(cell_vals):
    """Main effects (+/-1 coding) of load, var, T, demand and linear/quadratic RTT on cell means."""
    rows, ys = [], []
    for cid, y in cell_vals.items():
        if y is None:
            continue
        c = cid.split("-")
        load, var, T, dem, rtt = c[0], c[1], float(c[2][1:]), c[3], float(c[4][3:])
        rl = (rtt - 90.0) / 30.0
        rows.append([1, 1 if load == "high" else -1, 1 if var == "V2" else -1, 1 if T == 1.0 else -1,
                     1 if dem == "medium" else -1, rl, 3 * rl * rl - 2])
        ys.append(y)
    X, Y = np.array(rows, float), np.array(ys, float)
    beta, *_ = np.linalg.lstsq(X, Y, rcond=None)
    names = ["intercept", "load(high)", "var(V2)", "T(1s)", "demand(medium)", "rtt_lin", "rtt_quad"]
    return {n: float(b) for n, b in zip(names, beta)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--session", default="E2-S20261222")
    a = ap.parse_args()
    data = load(a.session)
    C = contrasts()
    out = dict(session=a.session, cells={}, pooled={}, profiles={}, criteria={}, factor_effects={}, consistency={})
    per = {k: {} for k in C}
    for cid, runs in data.items():
        cc = {}
        for k, (x, y) in C.items():
            d = diffs(runs, x, y)
            per[k][cid] = d
            cc[k] = ci(d, cid + k)
        for r in OPS:
            for ag in E.AGES:
                fb = feedback(runs, r, ag)
                per.setdefault("K5_feedback %s@%g" % (r, ag), {})[cid] = fb
                cc["K5_feedback %s@%g" % (r, ag)] = ci(fb, cid + "fb" + r + str(ag))
        cc["levels"] = {k: float(np.mean([val(x, ("OL", k)) for x in runs])) for k in
                        ("BEST@0", "O_INST@0", "BAYES@0", "BAYES@0.25", "BAYES@1", "EWMA@0", "PC@0", "STALE@0.25")}
        cc["n_seeds"] = len(runs)
        cc["refresh_per_s"] = {k: float(np.mean([x["AU"][k]["refresh_per_s"] for x in runs])) for k in runs[0]["AU"]}
        cc["validity_OL"] = {k: float(np.mean([x["OL"]["rules"][k]["valid"] for x in runs]))
                             for k in runs[0]["OL"]["rules"]}
        out["cells"][cid] = cc
    for k, v in per.items():
        out["pooled"][k] = pooled(list(v.values()), k)
    profiles = sorted({cid.rsplit("-", 1)[0] for cid in data})
    for p in profiles:
        pc = [cid for cid in data if cid.rsplit("-", 1)[0] == p]
        out["profiles"][p] = {k: pooled([per[k][c] for c in pc], p + k) for k in per
                              if k.startswith(("K1_OL", "K2_CL", "F_bayes", "R ", "M ", "K3_aging PC", "K3_aging EWMA"))}
    # pre-registered criteria
    viable_cells = []
    for cid, cc in out["cells"].items():
        for r in OPS[1:]:
            for ag in KEY_AGES:
                k1, k2 = cc["K1_OL %s@%g-BEST@0" % (r, ag)], cc["K2_CL %s@%g-BEST@0" % (r, ag)]
                if k1 and k2 and k1["ci95"][1] < 0 and k2["ci95"][1] < 0:
                    viable_cells.append((cid, r, ag, k1["diff"], k2["diff"]))
    viable_profiles = []
    for p, pv in out["profiles"].items():
        for r in OPS[1:]:
            for ag in KEY_AGES:
                k1, k2 = pv.get("K1_OL %s@%g-BEST@0" % (r, ag)), pv.get("K2_CL %s@%g-BEST@0" % (r, ag))
                if k1 and k2 and k1["ci95"][1] < 0 and k2["ci95"][1] < 0 and max(k1["diff"], k2["diff"]) <= -1.0:
                    viable_profiles.append((p, r, ag, k1["diff"], k2["diff"]))
    bayes_viable = [(cid, ag) for cid, cc in out["cells"].items() for ag in (0.25, 1.0)
                    if cc["F_bayes BAYES@%g-BEST@0" % ag] and cc["F_bayes BAYES@%g-BEST@0" % ag]["ci95"][1] < 0]
    viol, tot = [], 0
    for cid, cc in out["cells"].items():
        for r in OPS:
            for ag in E.BAYES_AGES:
                x = cc["K4_prederr %s@%g-BAYES@%g" % (r, ag, ag)]
                if x:
                    tot += 1
                    if x["ci95"][1] < 0:
                        viol.append((cid, r, ag, x["diff"]))
    out["consistency"] = dict(bayes_reference_violations=viol, tested=tot, share=len(viol) / max(1, tot),
                              stop_threshold=0.10)
    out["criteria"] = dict(viable_cells=viable_cells, viable_profiles=viable_profiles,
                           llm_relevant_profiles=[v for v in viable_profiles if v[2] in LLM_AGES],
                           bayes_anticipation_beats_best_cells=bayes_viable,
                           advance=bool([v for v in viable_profiles if v[2] in LLM_AGES]),
                           stop_for_inconsistency=len(viol) / max(1, tot) > 0.10)
    for k in ("K1_OL PC@0.5-BEST@0", "K1_OL EWMA@0.5-BEST@0", "K2_CL PC@0.5-BEST@0", "F_bayes BAYES@0.25-BEST@0",
              "F_bayes BAYES@1-BEST@0", "K3_aging PC@0.5-PC@0", "K3_aging EWMA@1-EWMA@0", "R BEST@0-O_INST@0",
              "M BEST@0-BAYES@0"):
        out["factor_effects"][k] = factor_effects({cid: (cc[k]["diff"] if cc[k] else None)
                                                   for cid, cc in out["cells"].items()})
    path = os.path.join(ROOT, "analysis/continuum_v2/e2_%s.json" % a.session)
    with open(path, "w") as f:
        json.dump(out, f, indent=1, sort_keys=True)
    figures(out, a.session)
    print(json.dumps(out["criteria"], indent=1)[:3000])
    print(json.dumps(out["consistency"], indent=1)[:800])


def figures(out, session):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fd = os.path.join(ROOT, "reports/figures")
    os.makedirs(fd, exist_ok=True)
    profs = sorted(out["profiles"])
    fig, axes = plt.subplots(2, 4, figsize=(13, 6), sharey=False)
    for ax, p in zip(axes.flat, profs):
        pv = out["profiles"][p]
        for r, col in (("EWMA", "#3b6ea8"), ("PC", "#c0392b"), ("PQ", "#27ae60")):
            for mode, ls in (("K1_OL", "-"), ("K2_CL", "--")):
                ys = [pv["%s %s@%g-BEST@0" % (mode, r, a)]["diff"] for a in E.AGES]
                ax.plot(E.AGES, ys, ls, color=col, marker="o", ms=3, label="%s %s" % (r, mode[3:]))
        ys = [pv["F_bayes BAYES@%g-BEST@0" % a]["diff"] for a in E.BAYES_AGES]
        ax.plot(E.BAYES_AGES, ys, ":", color="k", marker="s", ms=3, label="BAYES (state) OL")
        ax.axhline(0, color="grey", lw=0.8)
        ax.set_title(p, fontsize=8)
        ax.set_xlabel("decision age (s)", fontsize=8)
    axes.flat[0].set_ylabel("J - J(best immediate) [ms]")
    axes.flat[0].legend(fontsize=6, frameon=False)
    fig.tight_layout()
    fig.savefig(os.path.join(fd, "e2_age_curves_%s.png" % session), dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    main()
