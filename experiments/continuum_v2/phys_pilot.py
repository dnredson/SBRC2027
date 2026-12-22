"""Physical pilot P-CQS (contention, queue formation, switching opportunities) - PREPARED, NOT EXECUTED.

Protocol: reports/CONTINUUM_V2_PHYS_PILOT_PROTOCOL.md.  Sites: Pi 4 (mist), Jetson Nano (fog) and a CPU-only
"cloud" stand-in on the controller with emulated WAN delay (no VM).  No LLM, no paid API, no GPU.

  plan       write the run plan (configs/continuum_v2/phys_pilot.plan.json) and print it; touches no device
  analyze    offline analysis of a recorded session (also used by the tests on synthetic data)
  execute    REFUSES unless --authorized PCQS-<date> is given and the plan hash matches (separate authorization)

Blocks (per run 300 s + 30 s warmup, telemetry with queue every T):
  C  contention:  open-loop Poisson at rho in {0.3, 0.6, 0.9} of slot capacity x background CPU load {off, e06b}
                  -> service-time inflation, queue length distribution, sojourn vs queue regression
  Q  queue dynamics: e06b regime-switching background + Poisson at rho = 0.7, T in {0.25, 1.0}
                  -> autocorrelation of the queue, regime dwell, predictability R2(h) of persistence / AR(1)
                     at horizons h in {0.1, 0.25, 0.5, 1, 2} s  (the E2 parameters, measured)
  S  switching:   the load of Q on mist and fog simultaneously + light paired probes (one tiny request to each
                  of the three sites at the same instant, 1 probe / 2 s) -> per-instant counterfactual best site,
                  share of time the best differs from the best constant, run lengths of the best site,
                  E[min_a J_a] vs min_a E[J_a] (switching gain), and its decay with decision age
"""
import argparse
import hashlib
import json
import math
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)

PLAN_PATH = os.path.join(ROOT, "configs/continuum_v2/phys_pilot.plan.json")
HORIZONS = (0.1, 0.25, 0.5, 1.0, 2.0)
AGES = (0.0, 0.25, 0.5, 1.0, 2.0)
CLOUD_RTTS = (60, 120)


def make_plan(seed=930001):
    runs = []
    for site in ("mist", "fog"):
        for bg in ("off", "e06b"):
            for rho in (0.3, 0.6, 0.9):
                runs.append(dict(block="C", site=site, rho=rho, background=bg, T=1.0, reps=2))
        for T in (0.25, 1.0):
            runs.append(dict(block="Q", site=site, rho=0.7, background="e06b", T=T, reps=3))
    for rtt in CLOUD_RTTS:
        runs.append(dict(block="S", site="all", rho=0.7, background="e06b", T=0.25, cloud_rtt_ms=rtt, reps=3,
                         probe_interval_s=2.0, probe_demand="low"))
    order, k = [], 0
    for r in runs:
        for rep in range(r["reps"]):
            order.append(dict(r, rep=rep, seed=seed + k))
            k += 1
    # balanced order: interleave blocks and sites so drift does not align with a factor
    order.sort(key=lambda x: (x["rep"], hashlib.sha256(json.dumps(x, sort_keys=True).encode()).hexdigest()))
    per_run_s = 330 + 40           # load + warmup + setup/teardown
    plan = dict(name="P-CQS", status="prepared-not-executed", warmup_s=30, duration_s=300, runs=order,
                n_runs=len(order), est_wall_h=round(len(order) * per_run_s / 3600, 2),
                guards=["no LLM / GPU", "no paid API", "no VM: cloud = CPU worker on controller + tc netem delay on "
                        "the controller's loopback-side veth (requires sudo, prepared separately)",
                        "do not run while other projects use the controller CPU heavily", "records keep no addresses"],
                outputs="data/continuum_v2/phys_pilot/<session>/")
    plan["sha256"] = hashlib.sha256(json.dumps(order, sort_keys=True).encode()).hexdigest()
    return plan


# ------------------------------------------------------------------ offline analysis (pure functions)
def _pairs_at_horizon(series, h, tol):
    """series: sorted [(t, q)].  Pairs (q(t), q(t+h)) with the second sample within tol of t+h."""
    ts = [t for t, _ in series]
    import bisect
    out = []
    for t, q in series:
        j = bisect.bisect_left(ts, t + h - tol)
        if j < len(ts) and abs(ts[j] - (t + h)) <= tol:
            out.append((q, series[j][1]))
    return out


def predictability(series, horizons=HORIZONS, tol=None):
    """R2 of persistence (q(t+h) ~ q(t)) and of the best AR(1)-to-mean predictor, per horizon."""
    if tol is None:
        dts = sorted(b[0] - a[0] for a, b in zip(series[:-1], series[1:]))
        tol = 0.5 * dts[len(dts) // 2] if dts else 0.05
    qs = [q for _, q in series]
    mu = sum(qs) / len(qs)
    var = sum((q - mu) ** 2 for q in qs) / len(qs)
    out = {}
    for h in horizons:
        p = _pairs_at_horizon(series, h, tol)
        if len(p) < 10 or var == 0:
            out[str(h)] = None
            continue
        x = [a for a, _ in p]
        y = [b for _, b in p]
        sse_pers = sum((b - a) ** 2 for a, b in p)
        mx, my = sum(x) / len(x), sum(y) / len(y)
        sxx = sum((a - mx) ** 2 for a in x)
        beta = 0.0 if sxx == 0 else sum((a - mx) * (b - my) for a, b in p) / sxx
        sse_ar = sum((b - (my + beta * (a - mx))) ** 2 for a, b in p)
        sst = sum((b - my) ** 2 for b in y)
        out[str(h)] = dict(n=len(p), r2_persistence=1 - sse_pers / sst if sst else None,
                           r2_ar1=1 - sse_ar / sst if sst else None, rho=beta)
    return out


def switching(probes, deadline_ms, w=3.0, ages=AGES):
    """probes: [(t, {site: e2e_ms})] paired probes.  Returns the physical analogues of the E2 quantities:
    O_INST = E[min_a J], CONST = min_a E[J_a], gain = CONST - O_INST, share of probes whose best != best constant,
    mean run length of the best site, and the cost of using the winner observed `age` seconds earlier (stale)."""
    J = lambda e: e + w * max(0.0, e - deadline_ms)  # noqa: E731
    rows = [(t, {a: J(e) for a, e in v.items()}) for t, v in probes if v and all(e is not None for e in v.values())]
    if not rows:
        return None
    sites = sorted(rows[0][1])
    mean_site = {a: sum(r[a] for _, r in rows) / len(rows) for a in sites}
    const = min(sites, key=mean_site.get)
    o_inst = sum(min(r.values()) for _, r in rows) / len(rows)
    best = [min(r, key=r.get) for _, r in rows]
    runs, cur = [], 1
    for a, b in zip(best[:-1], best[1:]):
        if a == b:
            cur += 1
        else:
            runs.append(cur)
            cur = 1
    runs.append(cur)
    stale = {}
    ts = [t for t, _ in rows]
    import bisect
    for age in ages:
        acc, n = 0.0, 0
        for i, (t, r) in enumerate(rows):
            j = bisect.bisect_right(ts, t - age + 1e-9) - 1
            if j < 0:
                continue
            acc += r[best[j]]
            n += 1
        stale[str(age)] = acc / n if n else None
    return dict(n=len(rows), O_INST=o_inst, CONST=mean_site[const], const_site=const, gain=mean_site[const] - o_inst,
                share_best_not_const=sum(b != const for b in best) / len(best), mean_run_probes=sum(runs) / len(runs),
                stale_winner=stale, mean_by_site=mean_site)


def contention(requests):
    """requests: [dict(rho, background, exec_ms, inflight_at_arrival, sojourn_ms)] -> per (rho, bg) summary and the
    sojourn ~ a + b * queue regression (what the queue-aware model assumes)."""
    groups = {}
    for r in requests:
        groups.setdefault((r["rho"], r["background"]), []).append(r)
    out = {}
    for (rho, bg), rs in sorted(groups.items()):
        ex = sorted(r["exec_ms"] for r in rs)
        q = [r["inflight_at_arrival"] for r in rs]
        s = [r["sojourn_ms"] for r in rs]
        mq, ms = sum(q) / len(q), sum(s) / len(s)
        sqq = sum((a - mq) ** 2 for a in q)
        b = 0.0 if sqq == 0 else sum((a - mq) * (c - ms) for a, c in zip(q, s)) / sqq
        out["rho%g-%s" % (rho, bg)] = dict(n=len(rs), exec_p50=ex[len(ex) // 2], exec_p95=ex[int(0.95 * (len(ex) - 1))],
                                           mean_queue=mq, p_queue_ge2=sum(a >= 2 for a in q) / len(q),
                                           sojourn_slope_ms_per_job=b, sojourn_intercept_ms=ms - b * mq)
    return out


# ------------------------------------------------------------------ guarded execution
def execute(args):
    if not args.authorized or not args.authorized.startswith("PCQS-"):
        raise SystemExit("REFUSED: the physical pilot needs a separate explicit authorization "
                         "(--authorized PCQS-<date>). Prepared only.")
    with open(PLAN_PATH) as f:
        plan = json.load(f)
    if args.plan_sha != plan["sha256"]:
        raise SystemExit("REFUSED: plan hash mismatch")
    raise SystemExit("REFUSED: execution path intentionally not wired in this preparation commit; "
                     "see protocol §7 (to be completed and reviewed when the pilot is authorized)")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("plan")
    a = sub.add_parser("analyze")
    a.add_argument("--session", required=True)
    e = sub.add_parser("execute")
    e.add_argument("--authorized", default="")
    e.add_argument("--plan-sha", default="")
    args = ap.parse_args()
    if args.cmd == "plan":
        plan = make_plan()
        with open(PLAN_PATH, "w") as f:
            json.dump(plan, f, indent=1, sort_keys=True)
        print("runs=%d  est_wall_h=%.2f  sha=%s" % (plan["n_runs"], plan["est_wall_h"], plan["sha256"][:16]))
    elif args.cmd == "analyze":
        raise SystemExit("no physical session recorded yet")
    else:
        execute(args)


if __name__ == "__main__":
    main()
