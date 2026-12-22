"""Break-even decision latency d* and the validity horizon of a decision (replay, synthetic, exploratory).

Definitions (objective J = end-to-end + w * max(0, end-to-end - deadline), snapshot.score):
  R_h        mean regret of immediate heuristic h against the zero-latency Oracle (d = 0).
  J*(d)      mean objective of the CLAIRVOYANT delayed Oracle: blocks the request for d, then picks the best
             site for the state found at application (no decider can do better with latency d).
  d*_h       smallest d with J*(d) >= J_h(0): above it, no blocking per-request decider, however good,
             beats the immediate heuristic h.
  Bound      if (A1) the decision is on the critical path (its latency adds to end-to-end), (A2) the
             context is marginally stationary over d (E[min_l c_l(x(d))] = E[min_l c_l(x(0))]) and (A3) the
             penalty is non-decreasing in end-to-end, then J*(d) >= J*(0) + d, hence d*_h <= R_h.
             A2 is checked empirically below; in the characterisation set it is violated BY CONSTRUCTION
             (snapshots are selected at t0 to be hard; the hidden state is a random walk reflected at 0).
  Anticipation / reuse (A1 removed): a decision prepared L before it is applied (or reused L after it was
             made) adds no latency, but acts on a context aged by L.  J_ant(L, h) = mean objective of the
             label h chose at t0 evaluated at the state of t0 + L, without added latency.  The validity
             horizon L*_h is the largest L for which the ANTICIPATED ORACLE still beats the best immediate
             heuristic: an upper bound on the lead time any anticipating (or reusing) decider may have.

Outputs analysis/continuum_v2/dstar.json.  Reproducible (fixed bootstrap seed); no network, no GPU.
python3 experiments/continuum_v2/dstar_analysis.py
"""
import json
import os
import random
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
from freshbind.continuum import snapshot as S, strategies as ST  # noqa: E402

D_GRID_MS = list(range(0, 201)) + list(range(205, 1001, 5))
BOOT = 1000
LLM_CALLS = {"qwen3.6:35b": "data/continuum_v2/llm_bench/S20261222a/calls.jsonl",
             "qwen2.5:1.5b-instruct-q4_1": "data/continuum_v2/llm_bench/S20261222b/calls.jsonl"}
LLM_SESSIONS = {"qwen3.6:35b": "analysis/continuum_v2/llm_bench_S20261222a.json",
                "qwen2.5:1.5b-instruct-q4_1": "analysis/continuum_v2/llm_bench_S20261222b.json"}


def j_oracle_at(s, d):
    return min(S.score(s, x["label"], d)["objective"] for x in s["sites"])


def j_label_at_state(s, label, lag_s):
    """Objective of `label` applied at the state of t0 + lag, WITHOUT adding lag to end-to-end."""
    site = next(x for x in s["sites"] if x["label"] == label)
    cpu, q = S.hidden_at(site, lag_s)
    c = S.completion_ms(S.site_profile(site), s["klass"], cpu, q)
    return c + S.PENALTY_W * max(0.0, c - s["deadline_ms"])


def min_completion_at(s, lag_s):
    out = []
    for site in s["sites"]:
        cpu, q = S.hidden_at(site, lag_s)
        out.append(S.completion_ms(S.site_profile(site), s["klass"], cpu, q))
    return min(out)


def mean(xs):
    return sum(xs) / len(xs) if xs else None


def tables(snaps, heur):
    """Per-snapshot vectors, so that the bootstrap resamples snapshots, not numbers."""
    jstar = {d: [j_oracle_at(s, d) for s in snaps] for d in D_GRID_MS}
    jh = {h: [S.score(s, heur[h][k], 0.0)["objective"] for k, s in enumerate(snaps)] for h in heur}
    return jstar, jh


def dstar(idx, jstar, jh_vec):
    """Crossing of J*(d) with J_h(0), linearly interpolated between grid points (sub-ms)."""
    jh = mean([jh_vec[i] for i in idx])
    prev_d, prev_j = None, None
    for d in D_GRID_MS:
        j = mean([jstar[d][i] for i in idx])
        if j >= jh:
            if prev_d is None or j == prev_j:
                return float(d)
            return prev_d + (d - prev_d) * (jh - prev_j) / (j - prev_j)
        prev_d, prev_j = d, j
    return None


def ci(xs):
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    return [xs[int(0.025 * (len(xs) - 1))], xs[int(0.975 * (len(xs) - 1))]]


def analyse(snaps, label):
    names = [h for h in ST.HEURISTICS if h != "oracle"]
    heur = {h: [ST.HEURISTICS[h](s)[0] for s in snaps] for h in names}
    jstar, jh = tables(snaps, heur)
    n = len(snaps)
    idx_all = list(range(n))
    rnd = random.Random("dstar-boot-%s" % label)
    boots = [[rnd.randrange(n) for _ in range(n)] for _ in range(BOOT)]
    j0 = mean(jstar[0])
    out = dict(n=n, J_oracle_d0=j0, heuristics={})
    for h in names:
        R = mean(jh[h]) - j0
        d_point = dstar(idx_all, jstar, jh[h])
        d_boot = [dstar(b, jstar, jh[h]) for b in boots]
        r_boot = [mean([jh[h][i] for i in b]) - mean([jstar[0][i] for i in b]) for b in boots]
        holds = [d is not None and d <= r + 1e-9 for d, r in zip(d_boot, r_boot)]
        viol = [(r, d - r) for d, r in zip(d_boot, r_boot) if d is not None and d > r + 1e-9]
        out["heuristics"][h] = dict(R_ms=round(R, 3), R_ci95=ci(r_boot), dstar_ms=round(d_point, 3),
                                    dstar_ci95=[round(x, 2) for x in ci(d_boot)],
                                    bound_dstar_le_R_share=sum(holds) / len(holds),
                                    bound_max_violation_ms=round(max(v for _, v in viol), 3) if viol else 0.0,
                                    bound_violations_min_R_ms=round(min(r for r, _ in viol), 2) if viol else None)
    best = min(names, key=lambda h: mean(jh[h]))
    out["best_immediate"] = best
    # A2: marginal stationarity of the best achievable completion over the lag
    out["A2_stationarity"] = {str(L): dict(mean_min_completion_ms=round(mean([min_completion_at(s, L) for s in snaps]), 3))
                              for L in S.OFFSETS_S}
    # slope of J*(d) on the first constant-state segment (expected 1 + w * P(deadline missed) )
    seg = [d for d in D_GRID_MS if d < S.OFFSETS_S[1] * 1e3]
    out["Jstar_slope_first_segment"] = round((mean(jstar[seg[-1]]) - mean(jstar[seg[0]])) / (seg[-1] - seg[0]), 4)
    # anticipation / reuse: decide at t0, apply at t0 + L, no latency on the critical path
    ant = {}
    orc = [S.oracle_label(s) for s in snaps]
    for L in S.OFFSETS_S:
        row = dict(anticipated_oracle=round(mean([j_label_at_state(s, orc[k], L) for k, s in enumerate(snaps)]), 3))
        for h in names:
            row[h] = round(mean([j_label_at_state(s, heur[h][k], L) for k, s in enumerate(snaps)]), 3)
        row["oracle_at_L"] = round(mean([min(j_label_at_state(s, x["label"], L) for x in s["sites"])
                                         for s in snaps]), 3)
        ant[str(L)] = row
    jb = mean(jh[best])
    valid = [L for L in S.OFFSETS_S if ant[str(L)]["anticipated_oracle"] < jb]
    out["anticipation"] = dict(table=ant, reference_best_immediate=round(jb, 3),
                               validity_horizon_s_upper_bound=max(valid) if valid else None,
                               note=("largest tabulated lag at which the oracle decision taken at t0 still beats the "
                                     "best immediate heuristic when applied at t0+L; grid-limited (OFFSETS_S)"))
    return out


def llm_vs_dstar(res):
    rows = {}
    for model, path in LLM_SESSIONS.items():
        p = os.path.join(ROOT, path)
        if not os.path.exists(p):
            continue
        with open(p) as f:
            a = json.load(f)
        m = a["models"].get(model, {})
        for key in ("warm/conventional", "warm/temporal", "warm/uncertainty"):
            if key in m:
                rows["%s %s" % (model, key)] = dict(wall_ms_p50=m[key]["wall_ms"]["p50"])
    best = res["all"]["best_immediate"]
    d = res["all"]["heuristics"][best]["dstar_ms"]
    for r in rows.values():
        r["ratio_to_dstar_best"] = round(r["wall_ms_p50"] / d, 1) if d else None
    return dict(reference=best, dstar_ms=d, models=rows)


def anticipated_llm(snaps, best):
    """The ACTUAL local-LLM choices (warm phase, same 120 snapshots) used as anticipated decisions: decided on
    the snapshot, applied L later, with no latency on the critical path (invalid answer -> last_value)."""
    by_id = {s["id"]: s for s in snaps}
    jb = mean([S.score(s, ST.HEURISTICS[best](s)[0], 0.0)["objective"] for s in snaps])
    out = dict(reference=best, reference_J=round(jb, 3), rows={})
    for model, path in LLM_CALLS.items():
        p = os.path.join(ROOT, path)
        if not os.path.exists(p):
            continue
        labels = {}
        with open(p) as f:
            for line in f:
                c = json.loads(line)
                if c.get("phase") == "warm" and c.get("model") == model:
                    labels[(c["snap"], c["info"])] = c.get("label")
        for info in S.INFO_LEVELS:
            got = [(by_id[sid], lab) for (sid, inf), lab in labels.items() if inf == info and sid in by_id]
            if not got:
                continue
            row = {}
            for L in S.OFFSETS_S:
                js = [j_label_at_state(s, lab or ST.last_value(s)[0], L) for s, lab in got]
                row[str(L)] = round(mean(js) - jb, 3)
            out["rows"]["%s %s" % (model, info)] = dict(n=len(got), delta_J_vs_best_immediate_by_lag_s=row)
    return out


def main():
    with open(os.path.join(ROOT, "data/continuum_v2/snapshots/bench.json")) as f:
        snaps = json.load(f)["snapshots"]
    res = dict(exploratory=True, synthetic=True, snapshots="data/continuum_v2/snapshots/bench.json",
               bootstrap=BOOT, d_grid_ms="0..200 step 1, 205..1000 step 5", penalty_w=S.PENALTY_W,
               assumptions=dict(A1="decision latency adds to end-to-end (blocking, per request)",
                                A2="context marginally stationary over the decision horizon",
                                A3="penalty non-decreasing in end-to-end"))
    res["all"] = analyse(snaps, "all")
    for k in ("low", "medium"):
        res["class_" + k] = analyse([s for s in snaps if s["klass"] == k], k)
    res["llm_latency_vs_dstar"] = llm_vs_dstar(res)
    res["anticipated_llm"] = anticipated_llm(snaps, res["all"]["best_immediate"])
    out = os.path.join(ROOT, "analysis/continuum_v2/dstar.json")
    with open(out, "w") as f:
        json.dump(res, f, indent=1, sort_keys=True)
    a = res["all"]
    print("best immediate:", a["best_immediate"])
    for h, r in sorted(a["heuristics"].items(), key=lambda kv: kv[1]["R_ms"]):
        print("  %-12s R=%7.2f ms  d*=%6.2f ms CI%s  bound d*<=R holds in %.0f%% of bootstrap" % (
            h, r["R_ms"], r["dstar_ms"], r["dstar_ci95"], 100 * r["bound_dstar_le_R_share"]))
    for k in ("class_low", "class_medium"):
        c = res[k]
        worst = min(c["heuristics"].items(), key=lambda kv: kv[1]["bound_dstar_le_R_share"])
        print("%s: best %s d*=%.2f ms; weakest bound: %s holds %.1f%%, max violation %.3f ms, only when R >= %s ms" % (
            k, c["best_immediate"], c["heuristics"][c["best_immediate"]]["dstar_ms"], worst[0],
            100 * worst[1]["bound_dstar_le_R_share"], worst[1]["bound_max_violation_ms"],
            worst[1]["bound_violations_min_R_ms"]))
    print("J* slope first segment:", a["Jstar_slope_first_segment"])
    print("A2:", {k: v["mean_min_completion_ms"] for k, v in a["A2_stationarity"].items()})
    print("validity horizon (upper bound):", a["anticipation"]["validity_horizon_s_upper_bound"], "s")
    for L, row in a["anticipation"]["table"].items():
        print("   L=%5s s  anticipated oracle %7.2f | best immediate %7.2f | anticipated %s %7.2f | lv %7.2f" % (
            L, row["anticipated_oracle"], a["anticipation"]["reference_best_immediate"], a["best_immediate"],
            row[a["best_immediate"]], row["last_value"]))
    print(json.dumps(res["llm_latency_vs_dstar"], indent=1))
    print("anticipated LLM choices, J - J(best immediate) [ms] at lag L (no latency on the critical path):")
    for k, r in res["anticipated_llm"]["rows"].items():
        d = r["delta_J_vs_best_immediate_by_lag_s"]
        print("  %-42s n=%3d  L=0: %+8.2f  L=0.5: %+8.2f  L=1: %+8.2f" % (k, r["n"], d["0.0"], d["0.5"], d["1.0"]))


if __name__ == "__main__":
    main()
