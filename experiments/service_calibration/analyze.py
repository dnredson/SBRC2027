"""Registered analysis of the physical service-model calibration (experiments/service_calibration/PROTOCOL.md).

Unit of replication: the SESSION (3 sessions, independent seeds, separated in time).  Requests inside a step are
correlated measurements of one configuration and are only summarised (medians), never treated as replicates.
Models are fitted on STEP medians (one point per session x level), so every step weighs the same.

Per request (measurement window only): service = exec_mono_ms (worker pool child, node CLOCK_MONOTONIC);
process CPU time exec_cpu_ms; queue_mono_ms; controller-observed dispatch_mono_ms; non-service part
net_ms = dispatch_mono_ms - exec_mono_ms; the policy SIGNAL u = last telemetry CPU of the target node in the
decision snapshot (what a policy can see before deciding).  Reference (diagnostic only, never a predictor):
truth CPU of the node and of the core the child ran on, from the truth sample at or before the child's
start, compared IN THE NODE'S OWN CLOCK DOMAIN (truth `mono` vs child_mono_start, both node CLOCK_MONOTONIC).

Models, per (device, mechanism):
  const  s = median of training step medians;
  v2     s = points * us_per_point * c_v2(u) / 1000 (historical coefficients, nothing fitted);
  pwl    s = a + b1*min(u, u0) + b2*max(0, u - u0) (hinge, both slopes free: decision D-S1), least squares on
         training step medians (u = step median signal); u0 in {10, 20, ..., 90} chosen by inner
         leave-one-session-out inside the training sessions.
Error: per step, median over requests of |s - s_hat(u_request)|; a fold's error = mean over its steps.
Validation: leave-one-session-out (LOSO, 3 folds) and leave-one-level-out (LOLO, 6 folds, all sessions).
Eligibility (registered): pwl (or v2) is eligible over const for (device, mechanism) iff its LOSO error is lower
in EVERY fold and the mean reduction is >= max(0.5 ms, 5 % of the const error).  Otherwise const is retained
and the result is recorded as "CPU signal adds no detectable predictive information" for that cell.
Load effect (presence / evidence of absence / inconclusive), per (device, mechanism), with margin
m = max(1 ms, 5 % of the pooled level-0 median): present iff median(100) - median(0) > m in all 3 sessions (or
the same for 90 %); evidence of absence iff |median(L) - median(0)| <= m for every level and session;
otherwise inconclusive.
Destination ordering (internal, LOSO, per mechanism): for every combination of levels (Pi, Jetson, cloud) of the
held-out session, observed latency per destination = step median dispatch_mono_ms; predicted = training median
net_ms + s_hat(step median signal).  Metrics: argmin agreement, mean regret (ms), weighted pairwise agreement.
External ordering (optional, M1 models): fixed-route diagnostic runs, per req_id and block.

Acceptance checks (reported; registered consequences in PROTOCOL.md): all units DONE and manifests verified,
108 steps, per step n_ok >= 95 % of expected and no timeouts, affinity verified at every step, M2 children ran on
the designated core (>= 99 % of requests), M1 children kept the original affinity, loadgen exit 0, no safety
stop, realised load (truth median minus level) within +-10 pp for levels < 100 on Pi/Jetson (flag only).

Usage: analyze.py <campaign_dir> [--fixed-routes <fixed-routes campaign dir>] [--out summary.json]
                  [--freeze <models dir>]
"""
import argparse
import bisect
import collections
import glob
import hashlib
import itertools
import json
import os
import statistics
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, ROOT)
from freshbind.decision_rule import cost as c_v2  # noqa: E402
from freshbind.testbed import campaign as C  # noqa: E402

U0_GRID = list(range(10, 100, 10))
MODELS = ("const", "v2", "pwl")


def jl(p):
    with open(p) as f:
        return [json.loads(l) for l in f if l.strip()]


def med(x):
    x = [v for v in x if v is not None]
    return statistics.median(x) if x else None


def q(x, p):
    x = sorted(v for v in x if v is not None)
    if not x:
        return None
    k = (len(x) - 1) * p
    lo = int(k)
    hi = min(lo + 1, len(x) - 1)
    return x[lo] + (x[hi] - x[lo]) * (k - lo)


# ------------------------------------------------------------------ loading
def load(campaign):
    matrix = json.load(open(os.path.join(campaign, "matrix.json")))
    steps, reqs, units = [], [], []
    for s in matrix["sessions"]:
        for d in matrix["devices"]:
            u = os.path.join(campaign, s["name"], d)
            ok = C.verify(u)
            units.append(dict(session=s["name"], device=d, done=ok))
            if not ok:
                continue
            nodes = {n["name"]: n for n in json.load(open(os.path.join(u, "nodes.json")))}
            decs = {}
            for r in jl(os.path.join(u, "decisions.jsonl")):
                decs[(r["req_id"], round(r.get("t_gen") or 0, 6))] = r
            tr = sorted(jl(os.path.join(u, "truth", "truth-%s.jsonl" % d)), key=lambda r: r.get("mono", 0))
            tmono = [r.get("mono") for r in tr]
            for st in jl(os.path.join(u, "steps.jsonl")):
                st = dict(st, session=s["name"], device=d)
                rq = jl(os.path.join(u, "requests-step%02d.jsonl" % st["step"]))
                rows = []
                for r in rq:
                    x = decs.get((r["req_id"], round(r.get("t_gen") or 0, 6)))
                    row = dict(session=s["name"], device=d, step=st["step"], level=st["level"],
                               mechanism=st["mechanism"], ok=bool(r.get("ok")), points=r["params"]["points"],
                               e2e_mono_ms=r.get("e2e_mono_ms"))
                    if x and x.get("ok"):
                        snap = (x.get("snapshot") or {}).get(d) or {}
                        row.update(exec_ms=x.get("exec_mono_ms"), exec_cpu_ms=x.get("exec_cpu_ms"),
                                   queue_ms=x.get("queue_mono_ms"), dispatch_ms=x.get("dispatch_mono_ms"),
                                   u=snap.get("last_cpu"), age_s=snap.get("age_s"), inflight=x.get("inflight_at_arrival"),
                                   cpu_at_start=x.get("cpu_at_start"), cpu_at_end=x.get("cpu_at_end"),
                                   child_allowed=x.get("child_allowed"))
                        if row["dispatch_ms"] is not None and row["exec_ms"] is not None:
                            row["net_ms"] = row["dispatch_ms"] - row["exec_ms"]
                        m0 = x.get("child_mono_start")
                        if m0 is not None and tmono and tmono[0] is not None:
                            i = bisect.bisect_right(tmono, m0) - 1
                            if i >= 0:
                                row["ref_cpu"] = tr[i]["cpu"]
                                cores = tr[i].get("cores") or {}
                                if row["cpu_at_start"] is not None:
                                    row["ref_core_cpu"] = cores.get(str(row["cpu_at_start"]))
                        row["us_per_point"] = nodes[d].get("us_per_point")
                    rows.append(row)
                # realised load over the step's execution span (node clock domain)
                spans = [decs.get((r["req_id"], round(r.get("t_gen") or 0, 6))) for r in rq]
                spans = [(x["child_mono_start"], x["child_mono_end"]) for x in spans if x and x.get("child_mono_start")]
                if spans and tmono and tmono[0] is not None:
                    lo, hi = min(a for a, _ in spans), max(b for _, b in spans)
                    win = [r for r in tr if lo <= r["mono"] <= hi]
                    st["truth_cpu_median"] = med([r["cpu"] for r in win])
                    st["truth_freq_mhz_median"] = med([statistics.mean(r["freq_khz"]) / 1000.0 for r in win
                                                       if r.get("freq_khz")])
                    temps = [r["temp_c"] for r in win if r.get("temp_c") is not None]
                    st["temp_c_max"] = max(temps) if temps else None
                st["n_requests"] = len(rq)
                steps.append(st)
                reqs.extend(rows)
    return matrix, units, steps, reqs


# ------------------------------------------------------------------ step summaries
def summarise_steps(steps, reqs, matrix):
    by = collections.defaultdict(list)
    for r in reqs:
        by[(r["session"], r["device"], r["step"])].append(r)
    out = []
    for st in steps:
        rows = [r for r in by[(st["session"], st["device"], st["step"])] if r["ok"] and r.get("exec_ms") is not None]
        m2 = matrix["m2_core"][st["device"]]
        rec = dict(session=st["session"], device=st["device"], step=st["step"], level=st["level"],
                   mechanism=st["mechanism"], n=len(rows), n_requests=st["n_requests"],
                   expected=int(st["measure_s"] * matrix["rate"]) - 1,
                   exec_ms=dict(median=med([r["exec_ms"] for r in rows]), p10=q([r["exec_ms"] for r in rows], .1),
                                p90=q([r["exec_ms"] for r in rows], .9), mean=statistics.mean([r["exec_ms"] for r in rows]) if rows else None),
                   exec_cpu_ms=med([r.get("exec_cpu_ms") for r in rows]),
                   cpu_share=med([r["exec_cpu_ms"] / r["exec_ms"] for r in rows if r.get("exec_cpu_ms") and r["exec_ms"]]),
                   queue_ms=med([r.get("queue_ms") for r in rows]), net_ms=med([r.get("net_ms") for r in rows]),
                   dispatch_ms=med([r.get("dispatch_ms") for r in rows]), u=med([r.get("u") for r in rows]),
                   u_p10=q([r.get("u") for r in rows], .1), u_p90=q([r.get("u") for r in rows], .9),
                   age_s=med([r.get("age_s") for r in rows]), ref_cpu=med([r.get("ref_cpu") for r in rows]),
                   ref_core_cpu=med([r.get("ref_core_cpu") for r in rows]),
                   on_m2_core=(sum(1 for r in rows if r.get("cpu_at_start") == m2) / len(rows)) if rows else None,
                   affinity_ok=st.get("affinity_ok"), loadgen_rc=st.get("loadgen_rc"), reqgen_rc=st.get("reqgen_rc"),
                   n_timeout=st.get("n_timeout", 0), truth_cpu_median=st.get("truth_cpu_median"),
                   truth_freq_mhz_median=st.get("truth_freq_mhz_median"), temp_c_max=st.get("temp_c_max"))
        out.append(rec)
    return out


# ------------------------------------------------------------------ models
def fit_pwl_fixed(points, u0):
    """Least squares hinge s = a + b1*min(u, u0) + b2*max(0, u - u0) on (u, s) step medians, both slopes free
    (decision D-S1, taken after the physical smoke and before any calibration data: DVFS can make service time
    DEcrease with load, so the monotone b >= 0 form registered in the draft cannot represent the bench).
    Degenerate designs fall back to fewer parameters (b2 only, then constant)."""
    import numpy as np
    us = np.array([u for u, _ in points], float)
    ys = np.array([y for _, y in points], float)
    x1, x2 = np.minimum(us, u0), np.maximum(0.0, us - u0)
    for cols in ((x1, x2), (x2,), ()):
        X = np.column_stack([np.ones_like(us)] + list(cols))
        if np.linalg.matrix_rank(X) == X.shape[1] and len(us) > X.shape[1]:
            beta = np.linalg.lstsq(X, ys, rcond=None)[0]
            b1 = float(beta[1]) if len(cols) == 2 else 0.0
            b2 = float(beta[-1]) if cols else 0.0
            return dict(a=float(beta[0]), b1=b1, b2=b2, u0=u0)
    return dict(a=float(ys.mean()) if len(ys) else None, b1=0.0, b2=0.0, u0=u0)


def pwl_eval(m, u):
    return m["a"] + m["b1"] * min(u, m["u0"]) + m["b2"] * max(0.0, u - m["u0"])


def pts(stepsum, sessions, levels=None):
    return [(s["u"], s["exec_ms"]["median"]) for s in stepsum if s["session"] in sessions and s["u"] is not None
            and s["exec_ms"]["median"] is not None and (levels is None or s["level"] in levels)]


def fit(stepsum, device, mech, sessions, levels=None):
    cell = [s for s in stepsum if s["device"] == device and s["mechanism"] == mech]
    p = pts(cell, sessions, levels)
    const = dict(c=med([s for _, s in p]))
    # inner leave-one-session-out for u0 (needs >= 2 training sessions)
    best, best_err = None, None
    if len(sessions) >= 2:
        for u0 in U0_GRID:
            errs = []
            for hold in sessions:
                tr = pts(cell, [x for x in sessions if x != hold], levels)
                te = pts(cell, [hold], levels)
                if len(tr) < 2 or not te:
                    continue
                m = fit_pwl_fixed(tr, u0)
                errs.append(statistics.mean(abs(s - pwl_eval(m, u)) for u, s in te))
            if errs and (best_err is None or statistics.mean(errs) < best_err - 1e-12):
                best, best_err = u0, statistics.mean(errs)
    if best is None:
        best = 0
    pwl = fit_pwl_fixed(p, best) if len(p) >= 2 else dict(a=const["c"], b1=0.0, b2=0.0, u0=0)
    us = [u for u, _ in p]
    return dict(const=const, pwl=pwl, domain_u=[min(us), max(us)] if us else None, n_steps=len(p))


def predict(model, name, row):
    u = row.get("u")
    if name == "const":
        return model["const"]["c"]
    if name == "v2":
        if u is None or row.get("us_per_point") is None:
            return None
        return row["points"] * row["us_per_point"] / 1000.0 * c_v2(u)
    if u is None:
        return None
    return pwl_eval(model["pwl"], u)


def step_errors(model, rows_by_step, steps_sel):
    """Per held-out step: median |s - s_hat| over its requests, plus signed median error."""
    out = {name: [] for name in MODELS}
    bias = {name: [] for name in MODELS}
    for st in steps_sel:
        rows = rows_by_step[(st["session"], st["device"], st["step"])]
        for name in MODELS:
            e = [r["exec_ms"] - predict(model, name, r) for r in rows if predict(model, name, r) is not None]
            if e:
                out[name].append(med([abs(v) for v in e]))
                bias[name].append(dict(level=st["level"], session=st["session"], err=med(e)))
    return out, bias


def validate(stepsum, reqs, matrix):
    rows_by_step = collections.defaultdict(list)
    for r in reqs:
        if r["ok"] and r.get("exec_ms") is not None:
            rows_by_step[(r["session"], r["device"], r["step"])].append(r)
    sessions = [s["name"] for s in matrix["sessions"]]
    res = {}
    for d in matrix["devices"]:
        for mech in matrix["mechanisms"]:
            cell = [s for s in stepsum if s["device"] == d and s["mechanism"] == mech]
            have = sorted(set(s["session"] for s in cell))
            key = "%s/%s" % (d, mech)
            r = dict(loso=[], lolo=[], bias=[])
            for hold in have:
                train = [x for x in have if x != hold]
                if not train:
                    continue
                m = fit(stepsum, d, mech, train)
                errs, bias = step_errors(m, rows_by_step, [s for s in cell if s["session"] == hold])
                r["loso"].append(dict(held_out=hold, u0=m["pwl"]["u0"], model=m,
                                      error={k: statistics.mean(v) if v else None for k, v in errs.items()}))
                r["bias"].append(dict(held_out=hold, bias=bias))
            for lvl in matrix["levels"]:
                levels = [x for x in matrix["levels"] if x != lvl]
                m = fit(stepsum, d, mech, have, levels)
                errs, _ = step_errors(m, rows_by_step, [s for s in cell if s["level"] == lvl])
                r["lolo"].append(dict(held_out_level=lvl, u0=m["pwl"]["u0"],
                                      error={k: statistics.mean(v) if v else None for k, v in errs.items()}))
            # eligibility
            elig = {}
            for name in ("pwl", "v2"):
                folds = [(f["error"][name], f["error"]["const"]) for f in r["loso"]
                         if f["error"][name] is not None and f["error"]["const"] is not None]
                if len(folds) < len(have) or not folds:
                    elig[name] = dict(eligible=False, reason="missing folds")
                    continue
                every = all(e < c for e, c in folds)
                red = statistics.mean(c - e for e, c in folds)
                cmean = statistics.mean(c for _, c in folds)
                margin = max(0.5, 0.05 * cmean)
                elig[name] = dict(eligible=bool(every and red >= margin), lower_in_every_fold=every,
                                  mean_reduction_ms=red, margin_ms=margin, const_error_ms=cmean,
                                  n_folds=len(folds))
            r["eligibility"] = elig
            r["chosen"] = "pwl" if elig.get("pwl", {}).get("eligible") else "const"
            res[key] = r
    return res


def load_effect(stepsum, matrix):
    out = {}
    for d in matrix["devices"]:
        for mech in matrix["mechanisms"]:
            cell = [s for s in stepsum if s["device"] == d and s["mechanism"] == mech and s["exec_ms"]["median"] is not None]
            if not cell:
                continue
            base = med([s["exec_ms"]["median"] for s in cell if s["level"] == 0])
            if base is None:
                continue
            m = max(1.0, 0.05 * base)
            per = collections.defaultdict(dict)
            for s in cell:
                per[s["session"]][s["level"]] = s["exec_ms"]["median"]
            deltas = {sess: {lvl: v[lvl] - v[0] for lvl in v if 0 in v} for sess, v in per.items()}
            present = any(all(deltas[s].get(L) is not None and deltas[s][L] > m for s in deltas) for L in (100, 90))
            absent = all(abs(v) <= m for s in deltas for v in deltas[s].values())
            out["%s/%s" % (d, mech)] = dict(margin_ms=m, level0_median_ms=base, deltas=deltas,
                                             classification="present" if present else
                                             ("evidence_of_absence" if absent else "inconclusive"),
                                             n_sessions=len(deltas))
    return out


def ordering_internal(stepsum, matrix, validation):
    """LOSO destination ordering, per mechanism, over every combination of levels of the held-out session."""
    out = {}
    devs = matrix["devices"]
    for mech in matrix["mechanisms"]:
        res = []
        for f_idx, hold in enumerate(sorted(set(s["session"] for s in stepsum))):
            models = {}
            net = {}
            for d in devs:
                folds = [f for f in validation["%s/%s" % (d, mech)]["loso"] if f["held_out"] == hold]
                if not folds:
                    break
                models[d] = folds[0]["model"]
                net[d] = med([s["net_ms"] for s in stepsum if s["device"] == d and s["mechanism"] == mech
                              and s["session"] != hold])
            if len(models) != len(devs):
                continue
            test = {(s["device"], s["level"]): s for s in stepsum if s["session"] == hold and s["mechanism"] == mech}
            agg = {name: dict(agree=0, regret=[], pair_w=0.0, pair_ok=0.0) for name in MODELS + ("chosen",)}
            n = 0
            for combo in itertools.product(matrix["levels"], repeat=len(devs)):
                st = [test.get((d, l)) for d, l in zip(devs, combo)]
                if any(x is None or x["dispatch_ms"] is None or x["u"] is None for x in st):
                    continue
                n += 1
                obs = [x["dispatch_ms"] for x in st]
                best = min(range(len(devs)), key=lambda i: obs[i])
                for name in MODELS + ("chosen",):
                    preds = []
                    for d, x in zip(devs, st):
                        mn = validation["%s/%s" % (d, mech)]["chosen"] if name == "chosen" else name
                        row = dict(u=x["u"], points=1300, us_per_point=matrix["_us_per_point"].get(d))
                        p = predict(models[d], mn, row)
                        preds.append(None if p is None else p + net[d])
                    if any(p is None for p in preds):
                        continue
                    pick = min(range(len(devs)), key=lambda i: preds[i])
                    a = agg[name]
                    a["agree"] += int(pick == best)
                    a["regret"].append(obs[pick] - obs[best])
                    for i, j in itertools.combinations(range(len(devs)), 2):
                        w = abs(obs[i] - obs[j])
                        a["pair_w"] += w
                        a["pair_ok"] += w * int((obs[i] < obs[j]) == (preds[i] < preds[j]))
            res.append(dict(held_out=hold, n_combos=n, **{name: dict(
                argmin_agreement=(a["agree"] / n) if n else None, mean_regret_ms=statistics.mean(a["regret"]) if a["regret"] else None,
                weighted_pair_agreement=(a["pair_ok"] / a["pair_w"]) if a["pair_w"] else None) for name, a in agg.items()}))
        out[mech] = res
    return out


def ordering_external(fr_campaign, frozen, net):
    """Fixed-route diagnostic (M1-like load): per block and req_id, predicted vs observed destination order."""
    runs = {}
    for rj in glob.glob(os.path.join(fr_campaign, "*", "run.json")):
        run = json.load(open(rj))["run"]
        if run.get("policy") != "fixed":
            continue
        d = os.path.dirname(rj)
        runs[(run["block"], run["fixed_node"])] = {r["req_id"]: r for r in jl(os.path.join(d, "decisions.jsonl"))}
    blocks = sorted(set(b for b, _ in runs))
    devs = sorted(frozen)
    out = []
    for b in blocks:
        if not all((b, d) in runs for d in devs):
            continue
        ids = set.intersection(*[set(runs[(b, d)]) for d in devs])
        agg = {name: dict(agree=0, regret=[]) for name in MODELS + ("chosen",)}
        n = 0
        for rid in sorted(ids):
            xs = [runs[(b, d)][rid] for d in devs]
            if not all(x.get("ok") and x.get("dispatch_mono_ms") is not None for x in xs):
                continue
            n += 1
            obs = [x["dispatch_mono_ms"] for x in xs]
            best = min(range(len(devs)), key=lambda i: obs[i])
            for name in MODELS + ("chosen",):
                preds = []
                for d, x in zip(devs, xs):
                    snap = (x.get("snapshot") or {}).get(d) or {}
                    mn = frozen[d]["chosen"] if name == "chosen" else name
                    row = dict(u=snap.get("last_cpu"), points=1300, us_per_point=frozen[d].get("us_per_point"))
                    p = predict(frozen[d]["model"], mn, row)
                    preds.append(None if p is None else p + net[d])
                if any(p is None for p in preds):
                    continue
                pick = min(range(len(devs)), key=lambda i: preds[i])
                agg[name]["agree"] += int(pick == best)
                agg[name]["regret"].append(obs[pick] - obs[best])
        out.append(dict(block=b, n=n, **{name: dict(argmin_agreement=a["agree"] / n if n else None,
                                                    mean_regret_ms=statistics.mean(a["regret"]) if a["regret"] else None)
                                         for name, a in agg.items()}))
    return out


def checks(matrix, units, stepsum, campaign):
    out = []
    out.append(dict(check="all_units_done", ok=all(u["done"] for u in units),
                    detail=[u for u in units if not u["done"]]))
    nexp = len(matrix["sessions"]) * len(matrix["devices"]) * len(matrix["levels"]) * len(matrix["mechanisms"])
    out.append(dict(check="all_steps_present", ok=len(stepsum) == nexp, n=len(stepsum), expected=nexp))
    out.append(dict(check="no_safety_stop", ok=not os.path.exists(os.path.join(campaign, "SAFETY_STOP.json"))))
    bad = [(s["session"], s["device"], s["step"]) for s in stepsum if s["n"] < 0.95 * s["expected"] or s["n_timeout"]]
    out.append(dict(check="requests_complete", ok=not bad, failing=bad))
    bad = [(s["session"], s["device"], s["step"]) for s in stepsum if not s["affinity_ok"]]
    out.append(dict(check="affinity_verified", ok=not bad, failing=bad))
    bad = [(s["session"], s["device"], s["step"], s["on_m2_core"]) for s in stepsum
           if s["mechanism"] == "M2" and (s["on_m2_core"] is None or s["on_m2_core"] < 0.99)]
    out.append(dict(check="m2_on_designated_core", ok=not bad, failing=bad))
    bad = [(s["session"], s["device"], s["step"]) for s in stepsum if s["loadgen_rc"] != 0]
    out.append(dict(check="loadgen_exit_0", ok=not bad, failing=bad))
    flag = [(s["session"], s["device"], s["step"], s["level"], s["truth_cpu_median"]) for s in stepsum
            if s["device"] != "cloud-luffyub" and s["level"] < 100 and s["truth_cpu_median"] is not None
            and abs(s["truth_cpu_median"] - s["level"]) > 10]
    out.append(dict(check="realised_load_within_10pp", ok=not flag, flag_only=True, flagged=flag))
    return out


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        h.update(f.read())
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("campaign")
    ap.add_argument("--fixed-routes", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--freeze", default="")
    a = ap.parse_args()
    matrix, units, steps, reqs = load(a.campaign)
    upp = {}
    for r in reqs:
        if r.get("us_per_point") is not None:
            upp[r["device"]] = r["us_per_point"]
    matrix["_us_per_point"] = upp
    stepsum = summarise_steps(steps, reqs, matrix)
    val = validate(stepsum, reqs, matrix)
    eff = load_effect(stepsum, matrix)
    order = ordering_internal(stepsum, matrix, val)
    sessions = sorted(set(s["session"] for s in stepsum))
    frozen = {}
    for d in matrix["devices"]:
        for mech in matrix["mechanisms"]:
            key = "%s/%s" % (d, mech)
            m = fit(stepsum, d, mech, sessions)
            frozen[key] = dict(device=d, mechanism=mech, chosen=val[key]["chosen"], model=m,
                               us_per_point=upp.get(d), demand_points=1300, training_sessions=sessions,
                               levels=matrix["levels"],
                               net_ms=med([s["net_ms"] for s in stepsum if s["device"] == d and s["mechanism"] == mech]))
    ext = None
    if a.fixed_routes:
        fz = {d: frozen["%s/M1" % d] for d in matrix["devices"]}
        ext = ordering_external(a.fixed_routes, fz, {d: fz[d]["net_ms"] for d in matrix["devices"]})
    chk = checks(matrix, units, stepsum, a.campaign)
    out = dict(analysis_sha256=sha256(os.path.abspath(__file__)), steps=stepsum, validation=val, load_effect=eff,
               ordering_internal=order, ordering_external_fixed_routes=ext, frozen=frozen, checks=chk,
               all_checks_ok=all(c["ok"] for c in chk if not c.get("flag_only")))
    path = a.out or os.path.join(a.campaign, "calibration_summary.json")
    with open(path, "w") as f:
        json.dump(out, f, indent=1, sort_keys=True)
    if a.freeze:
        os.makedirs(a.freeze, exist_ok=True)
        with open(os.path.join(a.freeze, "service_models.json"), "w") as f:
            json.dump(dict(frozen=frozen, source_summary_sha256=sha256(path),
                           rule="registered eligibility (PROTOCOL.md); chosen = pwl if eligible else const"),
                      f, indent=1, sort_keys=True)
    # console digest
    print("%-22s %8s %8s %8s  %-7s %s" % ("cell", "const", "v2", "pwl", "chosen", "load effect"))
    for key, r in val.items():
        e = {k: statistics.mean([f["error"][k] for f in r["loso"] if f["error"][k] is not None] or [float("nan")])
             for k in MODELS}
        print("%-22s %8.2f %8.2f %8.2f  %-7s %s" % (key, e["const"], e["v2"], e["pwl"], r["chosen"],
                                                   eff.get(key, {}).get("classification")))
    for mech, res in order.items():
        for f in res:
            print("ordering %s held=%s n=%d " % (mech, f["held_out"], f["n_combos"]) +
                  " ".join("%s:%.2f/%.1fms" % (k, f[k]["argmin_agreement"] or 0, f[k]["mean_regret_ms"] or 0)
                           for k in MODELS + ("chosen",)))
    print("checks:", "ALL OK" if out["all_checks_ok"] else [c["check"] for c in chk if not c["ok"]])


if __name__ == "__main__":
    main()
