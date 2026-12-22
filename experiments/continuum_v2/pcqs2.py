"""P-CQS v2 - physical pilot of telemetry fidelity x interval x class x load x device heterogeneity.
Protocol: reports/CONTINUUM_V2_PCQS2_PROTOCOL.md.  PREPARED; the physical `execute` refuses without authorization.
v1 (phys_pilot.py) is kept frozen because the review's regression witnesses describe it.

Design (one run = 300 s of load + 60 s warmup; Pi 4 = Wi-Fi, Jetson Nano = Ethernet, real network, no emulation;
LuffyUB = controller + load generator only):
  background load: open-loop Poisson request streams to each device (50/50 low/medium classes), modulated by a
      two-state regime (dwell 8 s / 3 s, ratio 3), rates set from the target utilisation rho of each device;
      the uniform streams are COMMON across conditions for the same seed id (thinning, not regeneration)
  decision probes: every 2.0 s (+U[0, 0.5) s jitter, seeded) one probe of the TARGET class is sent to BOTH devices at
      the same instant; the realised J of each alternative is the counterfactual of a decision at that instant
  telemetry: worker --queue-detail, agent at 4 Hz (interval 0.25 s); every message carries count AND work fields;
      lower rates are obtained by phase thinning of the same stream (paired); bytes are accounted per field subset
Rules evaluated offline on the same probes (causal: only messages DELIVERED to the controller before the probe
send instant are used; information age recorded per decision):
  fixed:<site>  count_cls  count_mix  work  work_age  (+ the same at 1 s and at the byte-matched rate)
  ewma_count    immediate EWMA on count x class service
Primary contrasts are DIFFERENCES between rules on the same probe (the noisy retrospective minimum cancels).
"""
import argparse
import bisect
import hashlib
import json
import math
import os
import random
import statistics
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)

PLAN_PATH = os.path.join(ROOT, "configs/continuum_v2/pcqs2.plan.json")
SITES = ("mist", "fog")
W_PEN = 1.0                                   # = snapshot.PENALTY_W used in E1/E2
DEADLINE_MS = {"low": 400.0, "medium": 900.0}
COUNT_FIELDS = ("node", "seq", "sample_ts", "send_ts", "q_n", "q_wait", "q_svc_ms", "q_ts")
WORK_FIELDS = COUNT_FIELDS + ("q_run", "q_wnext_ms", "q_cls")
LOADS = (0.5, 0.8)
HETERO = {"balanced": dict(mist=1.0, fog=1.0), "pi_heavy": dict(mist=1.0, fog=0.3)}
PHASES = dict(dev=2, screen=3)


# ------------------------------------------------------------------ plan
def make_plan(seed0=940001):
    runs = []
    for phase, reps in (("dev", PHASES["dev"]), ("screen", PHASES["screen"])):
        for rep in range(reps):
            sid = seed0 + (1000 if phase == "screen" else 0) + rep     # COMMON seed id across the 4 conditions
            block = []
            for load in LOADS:
                for het in HETERO:
                    block.append(dict(phase=phase, rep=rep, seed=sid, load=load, hetero=het,
                                      rho={s: load * HETERO[het][s] for s in SITES}, duration_s=300, warmup_s=60,
                                      probe_every_s=2.0, probe_jitter_s=0.5, agent_interval_s=0.25))
            rnd = random.Random("pcqs2-order-%s-%d" % (phase, rep))   # randomised order inside each block
            rnd.shuffle(block)
            runs += block
    instr = []
    for pair in range(4):                                             # instrumentation control, ABBA
        seq = ("off", "on") if pair % 2 == 0 else ("on", "off")
        for c in seq:
            instr.append(dict(phase="instr", pair=pair, detail=c, seed=seed0 + 5000 + pair, load=0.8,
                              hetero="balanced", rho={s: 0.8 for s in SITES}, duration_s=120, warmup_s=30))
    plan = dict(name="P-CQS v2", status="prepared-not-executed", runs=runs, instrumentation=instr,
                est_wall_min=round((len(runs) * (360 + 45) + len(instr) * (150 + 30)) / 60.0, 1),
                guards=["Pi + Jetson on the real network; no emulation, no sudo, no netem, no VM, no API, no GPU",
                        "LuffyUB only controller/load generator; any local execution must be labelled "
                        "'local high-performance server' and is outside this plan",
                        "abort on device temperature > 80 C, throttling, > 1% failed requests, invariant violation"])
    plan["sha256"] = hashlib.sha256(json.dumps([runs, instr], sort_keys=True).encode()).hexdigest()
    return plan


def arrival_stream(seed, site, duration, rho, svc_ms, regime=(8.0, 3.0, 3.0)):
    """Regime-modulated Poisson stream by THINNING a common dominating stream: the same seed id gives nested
    arrivals across rho levels (common random numbers).  Returns [(t, klass)]."""
    dwell_c, dwell_b, ratio = regime
    mean_svc = (svc_ms["low"] + svc_ms["medium"]) / 2e3
    lam_mean = rho / mean_svc
    lam_c = lam_mean * (dwell_c + dwell_b) / (dwell_c + ratio * dwell_b)
    r = random.Random("pcqs2-arr-%d-%s" % (seed, site))
    rr = random.Random("pcqs2-reg-%d-%s" % (seed, site))
    t, reg, switch, out = 0.0, 0, rr.expovariate(1 / dwell_c), []
    lam_ref = 2.0 * ratio * (1.0 * (dwell_c + dwell_b) / (dwell_c + ratio * dwell_b)) / mean_svc  # dominates rho <= 2
    while True:
        t += r.expovariate(lam_ref)
        u, k = r.random(), r.random()
        if t >= duration:
            return out
        while t >= switch:
            reg = 1 - reg
            switch += rr.expovariate(1 / (dwell_c if reg == 0 else dwell_b))
        lam = lam_c * (ratio if reg else 1.0)
        if u < lam / lam_ref:
            out.append((t, "low" if k < 0.5 else "medium"))


def schedule_hash(stream):
    return hashlib.sha256(json.dumps([[round(t, 6), k] for t, k in stream]).encode()).hexdigest()


def probe_times(seed, duration, every=2.0, jitter=0.5):
    r, out, t = random.Random("pcqs2-probe-%d" % seed), [], 0.0
    while True:
        t += every
        x = t + r.uniform(0, jitter)
        if x >= duration:
            return out
        out.append((x, "low" if r.random() < 0.5 else "medium"))


# ------------------------------------------------------------------ causal offline evaluation
def J(e2e_ms, klass):
    return e2e_ms + W_PEN * max(0.0, e2e_ms - DEADLINE_MS[klass])


def thin(msgs, interval, base=0.25):
    """Phase-thinned sub-streams of a 4 Hz agent stream: returns {phase: msgs} keeping seq % k == phase."""
    k = int(round(interval / base))
    if k < 1 or abs(k * base - interval) > 1e-9:
        raise ValueError("interval must be a multiple of the base interval")
    return {p: [m for m in msgs if m["seq"] % k == p] for p in range(k)}


def last_delivered(msgs, t_ctl):
    """Most recent message DELIVERED to the controller (recv_ts_ctl) strictly before t_ctl, or None."""
    best = None
    for m in msgs:
        if m["recv_ts_ctl"] < t_ctl and (best is None or m["recv_ts_ctl"] > best["recv_ts_ctl"]):
            best = m
    return best


def estimates(m, klass, svc_cls, svc_mix, age_s):
    """Backlog estimates (ms) from one message.  count_cls scales the count by the INCOMING class (E2 LV rule);
    count_mix by the mean of the observed class mix (composition-corrected, causal); work uses q_wnext_ms;
    work_age discounts the read age (drain) - all causal."""
    out = dict(count_cls=m["q_n"] * svc_cls, count_mix=m["q_n"] * svc_mix)
    if "q_wnext_ms" in m:
        out["work"] = m["q_wnext_ms"]
        out["work_age"] = max(0.0, m["q_wnext_ms"] - age_s * 1e3)
    return out


def evaluate(probes, streams, rtt_ms, svc, rates=(0.25, 1.0), offset=None):
    """probes: [dict(t_ctl, klass, J={site: realised J})]; streams: {site: [msgs]} (4 Hz, with recv_ts_ctl, q_ts);
    rtt_ms: {site: causal RTT estimate}; svc: {site: {klass: causal service estimate}};
    offset: {site: device clock - controller clock (s)}, measured before the run (NTP-style `clock` probes).
    Information age = probe send instant - queue read instant (q_ts, device clock, mapped to the controller clock).
    Returns per probe the J of every rule x rate (rate phases averaged).  Probes lacking telemetry are counted."""
    offset = offset or {}
    rows, missing = [], 0
    subs = {s: {r: thin(streams[s], r) for r in rates} for s in streams}
    for p in probes:
        row = dict(t=p["t_ctl"], klass=p["klass"], J=p["J"])
        for site in SITES:
            row["fixed:" + site] = p["J"][site]
        ok = True
        for r in rates:
            nph = len(subs[SITES[0]][r])
            acc = {}
            for ph in range(nph):
                est = {}
                for site in SITES:
                    m = last_delivered(subs[site][r][ph], p["t_ctl"])
                    if m is None:
                        ok = False
                        break
                    age = p["t_ctl"] - (m["q_ts"] - offset.get(site, 0.0))
                    mix = svc[site]["mix"]
                    e = estimates(m, p["klass"], svc[site][p["klass"]], mix, max(0.0, age))
                    est[site] = {k: J(rtt_ms[site] + svc[site][p["klass"]] + v, p["klass"]) for k, v in e.items()}
                if not ok:
                    break
                for rule in est[SITES[0]]:
                    pick = min(SITES, key=lambda s: (est[s][rule], s))
                    acc.setdefault(rule, []).append(p["J"][pick])
            if not ok:
                break
            for rule, v in acc.items():
                row["%s@%g" % (rule, r)] = statistics.mean(v)
        if ok:
            rows.append(row)
        else:
            missing += 1
    return rows, missing


def switching_gain(rows):
    """G = CONST - O_INST (>= 0): retrospective opportunity on the probed regime (not a deployable gain)."""
    const = min(statistics.mean(r["J"][s] for r in rows) for s in SITES)
    oinst = statistics.mean(min(r["J"].values()) for r in rows)
    return dict(G=const - oinst, CONST=const, O_INST=oinst,
                share_best_not_const=statistics.mean(
                    min(SITES, key=lambda s: r["J"][s]) != min(SITES, key=lambda s: statistics.mean(
                        x["J"][s] for x in rows)) for r in rows))


def run_contrasts(rows, pairs):
    """Run-level means of per-probe differences (the run is the experimental unit)."""
    out = {}
    for a, b in pairs:
        d = [r[a] - r[b] for r in rows if a in r and b in r]
        out["%s - %s" % (a, b)] = dict(mean=statistics.mean(d) if d else None, n_probes=len(d))
    return out


def message_bytes(m, fields):
    return len(json.dumps({k: m[k] for k in fields if k in m}, separators=(",", ":")).encode())


def byte_matched_interval(msgs, base=0.25):
    """Interval at which COUNT-only telemetry uses the same bytes/s as WORK telemetry at 1 s (rounded down to a
    multiple of the base interval, at least the base)."""
    bc = statistics.mean(message_bytes(m, COUNT_FIELDS) for m in msgs)
    bw = statistics.mean(message_bytes(m, WORK_FIELDS) for m in msgs)
    ival = 1.0 * bc / bw
    k = max(1, int(math.floor(ival / base + 1e-9)))
    return dict(bytes_count=bc, bytes_work=bw, interval_count_s=k * base)


def future_pairs(series, h, period):
    """Predictability support: strictly future targets, tolerance min(h/10, period/5); horizons shorter than the
    sampling period are UNSUPPORTED (returns [])."""
    if not h > 0 or not period > 0:
        raise ValueError("positive horizon and period required")
    ts = [t for t, _ in series]
    if any(a >= b for a, b in zip(ts, ts[1:])):
        raise ValueError("timestamps must increase")
    if h < period:
        return []
    tol, out = min(h / 10.0, period / 5.0), []
    for i, (t, x) in enumerate(series):
        j = bisect.bisect_left(ts, t + h, lo=i + 1)
        cand = [k for k in (j - 1, j) if i < k < len(ts)]
        if cand:
            k = min(cand, key=lambda a: abs(ts[a] - t - h))
            if abs(ts[k] - t - h) <= tol:
                out.append((x, series[k][1], ts[k] - t))
    return out


def n_runs(sd, delta, alpha=0.05, power=0.8, lo=4, hi=10):
    """Runs per condition for a paired run-level contrast: n = ceil(((z_a + z_b) sd / delta)^2) + 1 (t correction)."""
    za = statistics.NormalDist().inv_cdf(1 - alpha / 2)
    zb = statistics.NormalDist().inv_cdf(power)
    n = int(math.ceil(((za + zb) * sd / delta) ** 2)) + 1
    return max(lo, min(hi, n)), n


def execute(args):
    if not args.authorized.startswith("PCQS2-"):
        raise SystemExit("REFUSED: P-CQS v2 needs a separate explicit authorization (--authorized PCQS2-<date>).")
    with open(PLAN_PATH) as f:
        plan = json.load(f)
    if args.plan_sha != plan["sha256"]:
        raise SystemExit("REFUSED: plan hash mismatch")
    raise SystemExit("REFUSED: the physical execution path is reviewed and enabled only after authorization")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("plan")
    e = sub.add_parser("execute")
    e.add_argument("--authorized", default="")
    e.add_argument("--plan-sha", default="")
    a = ap.parse_args()
    if a.cmd == "plan":
        plan = make_plan()
        with open(PLAN_PATH, "w") as f:
            json.dump(plan, f, indent=1, sort_keys=True)
        print("runs=%d instr=%d est_wall_min=%.1f sha=%s" % (len(plan["runs"]), len(plan["instrumentation"]),
                                                             plan["est_wall_min"], plan["sha256"][:16]))
    else:
        execute(a)


if __name__ == "__main__":
    main()
