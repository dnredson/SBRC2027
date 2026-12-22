"""Causal, anonymised decision snapshots shared by every strategy (replay arm).

A snapshot holds only what the controller could know at the decision instant, per service site:
  observed : last CPU %, reported queue length, sample age, monitoring interval and the last
             8 (cpu, queue, t) messages; the per-class idle service time and the measured RTT
             (calibration facts, identical for all strategies)
  hidden   : the state at the decision instant (cpu_now, queue_now), used only by the Oracle and
             by the scoring of every strategy
Labels are anonymised per snapshot (A, B, C) with a balanced cycle over all label permutations, so
tier names ('cloud', 'jetson') never reach a language model and list position is balanced.

The generator here is SYNTHETIC: queue/CPU processes with calm and bursty regimes, parameters taken
from the historical CPU calibrations (Pi, Jetson) and, for the cloud site, an explicitly
hypothetical VM.  It exists to characterise deciders (latency, validity, agreement) on non-trivial
alternatives; it is not evidence about binding benefit on the physical bench.
"""
import hashlib
import itertools
import json
import math
import random

LABELS = ("A", "B", "C")
DEADLINE_MS = {"low": 130, "medium": 500}
# idle service time per class (ms) and measured application RTT (ms).  mist/fog: historical CPU
# fixed-route means (analysis/continuum_v2/audit_historical.json); cloud: HYPOTHETICAL vCPU at
# 2x the desktop CPU execution time, with an RTT drawn per snapshot from CLOUD_RTT_MS.
SITE_PROFILES = {
    "mist": dict(svc={"low": 20.2, "medium": 86.1}, rtt_ms=6.5, slots=1, load_k=0.25),
    "fog": dict(svc={"low": 67.5, "medium": 268.9}, rtt_ms=0.7, slots=1, load_k=0.35),
    "cloud": dict(svc={"low": 2.6, "medium": 9.8}, rtt_ms=None, slots=1, load_k=0.05),
}
CLOUD_RTT_MS = (25.0, 60.0, 120.0)
# hidden trajectory after the decision instant (s); the state applied at a decision delay d is the
# last trajectory point with offset <= d (step interpolation, no look-ahead)
OFFSETS_S = (0.0, 0.05, 0.1, 0.25, 0.5, 1.0, 2.0, 4.0, 8.0, 16.0)
PENALTY_W = 1.0     # objective J = completion + PENALTY_W * max(0, completion - deadline)


def service_ms(profile_svc, klass, cpu, load_k):
    """Service time for a class at background CPU u (mild, monotone above 60 %)."""
    return profile_svc[klass] * (1.0 + load_k * max(0.0, cpu - 60.0) / 40.0)


def completion_ms(site, klass, cpu, queue):
    """Completion time if the request joins a FIFO single-slot queue of length `queue`."""
    svc = service_ms(site["svc"], klass, cpu, site["load_k"])
    return site["rtt_ms"] + svc * (max(0.0, queue) + 1.0) / site["slots"]


def objective(site, klass, cpu, queue, deadline_ms):
    c = completion_ms(site, klass, cpu, queue)
    return c + PENALTY_W * max(0.0, c - deadline_ms)


def _regime_series(rnd, n, interval, calm):
    """(cpu, queue) messages every `interval` s.  Calm: slow drift; bursty: jumps and decays."""
    cpu = rnd.uniform(15, 85)
    q = rnd.choice((0, 0, 1, 2, 3)) if calm else rnd.choice((0, 2, 4, 6))
    out = []
    for _ in range(n):
        if calm:
            cpu = min(99.0, max(1.0, cpu + rnd.gauss(0, 3)))
            q = max(0, q + rnd.choice((-1, 0, 0, 0, 1)))
        else:
            cpu = min(99.0, max(1.0, cpu + rnd.gauss(0, 18)))
            q = max(0, q + rnd.choice((-3, -2, -1, 0, 1, 2, 4)))
        out.append((round(cpu, 1), int(q)))
    return out, calm


def _evolve(rnd, cpu, q, age, interval, calm):
    steps = max(0.0, age / interval)
    sd_c, sd_q = (3.0, 0.7) if calm else (18.0, 2.4)
    cpu_now = min(99.0, max(1.0, cpu + rnd.gauss(0, sd_c * math.sqrt(steps))))
    q_now = max(0, int(round(q + rnd.gauss(0, sd_q * math.sqrt(steps)))))
    return round(cpu_now, 1), q_now


def generate(n, seed, interval_s=5.0, classes=("low", "medium"), min_gap=0.10, quota=True):
    """n snapshots with non-trivial alternatives.  A candidate is kept only if the best site under
    the hidden state differs from the best site of (a) the idle-service ordering or (b) the stale
    observation, or if the relative top-two gap is below min_gap.  Rule fixed before any decider is
    evaluated; the share of rejected candidates is reported (`tries`).
    quota=True additionally balances the zero-delay Oracle winner across the three tiers (ceil(n/3)
    each), so that no fixed destination is near-optimal by construction.  This makes the set a
    CHARACTERISATION set with balanced alternatives, not a representative workload."""
    rnd = random.Random("continuum-v2-snapshots-%d" % seed)
    perms = list(itertools.permutations(LABELS))
    snaps, tries, wins = [], 0, {}
    cap = -(-n // 3)
    while len(snaps) < n:
        tries += 1
        klass = classes[len(snaps) % len(classes)] if rnd.random() < 0.5 else rnd.choice(classes)
        deadline = DEADLINE_MS[klass]
        rtt_cloud = rnd.choice(CLOUD_RTT_MS)
        sites = []
        for name in ("mist", "fog", "cloud"):
            prof = dict(SITE_PROFILES[name])
            if name == "cloud":
                prof["rtt_ms"] = rtt_cloud
            calm = rnd.random() < 0.5
            hist, _ = _regime_series(rnd, 8, interval_s, calm)
            age = rnd.uniform(0.05, interval_s) + rnd.choice((0.0, 0.0, interval_s))   # occasionally one lost message
            cpu, q = hist[-1]
            cpu_now, q_now = _evolve(rnd, cpu, q, age, interval_s, calm)
            traj, c_t, q_t, prev = [], cpu_now, q_now, 0.0
            for off in OFFSETS_S:
                if off > 0:
                    c_t, q_t = _evolve(rnd, c_t, q_t, off - prev, interval_s, calm)
                traj.append((off, c_t, q_t))
                prev = off
            sites.append(dict(site=name, svc_idle_ms=dict(prof["svc"]), rtt_ms=round(prof["rtt_ms"], 2),
                              slots=prof["slots"], load_k=prof["load_k"], interval_s=interval_s,
                              age_s=round(age, 3), last_cpu=cpu, queue=q,
                              hist_cpu=[h[0] for h in hist], hist_queue=[h[1] for h in hist],
                              hist_age_s=[round(age + interval_s * (7 - i), 3) for i in range(8)],
                              hidden=dict(cpu_now=cpu_now, queue_now=q_now, regime="calm" if calm else "bursty",
                                          traj=traj)))
        prof = {s["site"]: dict(svc=s["svc_idle_ms"], rtt_ms=s["rtt_ms"], slots=s["slots"], load_k=s["load_k"])
                for s in sites}
        true = {s["site"]: objective(prof[s["site"]], klass, s["hidden"]["cpu_now"], s["hidden"]["queue_now"],
                                     deadline) for s in sites}
        stale = {s["site"]: objective(prof[s["site"]], klass, s["last_cpu"], s["queue"], deadline) for s in sites}
        idle = {s["site"]: prof[s["site"]]["rtt_ms"] + prof[s["site"]]["svc"][klass] for s in sites}
        order = sorted(true, key=true.get)
        gap = (true[order[1]] - true[order[0]]) / max(1e-9, true[order[0]])
        if not (min(idle, key=idle.get) != order[0] or min(stale, key=stale.get) != order[0] or gap < min_gap):
            continue
        if quota and wins.get(order[0], 0) >= cap:
            continue
        wins[order[0]] = wins.get(order[0], 0) + 1
        perm = perms[len(snaps) % len(perms)]
        for s, lab in zip(sites, perm):
            s["label"] = lab
        sites.sort(key=lambda s: s["label"])
        snaps.append(dict(id="s%04d" % len(snaps), klass=klass, deadline_ms=deadline, sites=sites,
                          meta=dict(cloud_hypothetical=True, synthetic=True)))
    return dict(seed=seed, n=n, tries=tries, interval_s=interval_s, penalty_w=PENALTY_W, quota=quota, oracle_wins=wins,
                generator="freshbind/continuum/snapshot.py", snapshots=snaps)


def site_profile(s):
    return dict(svc=s["svc_idle_ms"], rtt_ms=s["rtt_ms"], slots=s["slots"], load_k=s["load_k"])


def hidden_at(s, delay_s):
    """Hidden (cpu, queue) when a decision taken at the snapshot instant is applied after delay_s."""
    cur = s["hidden"]["traj"][0]
    for pt in s["hidden"]["traj"]:
        if pt[0] <= delay_s + 1e-12:
            cur = pt
    return cur[1], cur[2]


def score(snap, label, delay_ms=0.0):
    """Outcome of dispatching to `label` after a decision that took delay_ms (None -> invalid label).
    end_to_end_ms = decision time + completion at the state found when the request arrives; the
    objective penalises the end-to-end excess over the deadline."""
    s = next((x for x in snap["sites"] if x["label"] == label), None)
    if s is None:
        return None
    cpu, q = hidden_at(s, delay_ms / 1e3)
    c = completion_ms(site_profile(s), snap["klass"], cpu, q)
    e2e = delay_ms + c
    return dict(completion_ms=c, end_to_end_ms=e2e, objective=e2e + PENALTY_W * max(0.0, e2e - snap["deadline_ms"]),
                miss=e2e > snap["deadline_ms"], site=s["site"], decision_ms=delay_ms)


def oracle_label(snap):
    return min((x["label"] for x in snap["sites"]), key=lambda lab: score(snap, lab)["objective"])


def regret(snap, label, delay_ms=0.0):
    """Regret against the zero-latency Oracle (privileged: knows the state, decides instantly)."""
    best = score(snap, oracle_label(snap))["objective"]
    got = score(snap, label, delay_ms)
    return None if got is None else got["objective"] - best


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


# ------------------------------------------------------------------ prompt rendering (anonymised)
INFO_LEVELS = ("conventional", "temporal", "uncertainty")

PROMPT_HEAD = """You route one computing request to one of several execution sites.
Goal: minimise the completion time; finishing after the deadline is penalised in proportion to the excess.
Request class: {klass}. Deadline: {deadline} ms.
Each site runs one request at a time in FIFO order. Expected completion ~ network RTT + service time x (queue + 1).
Sites:
{table}
Answer only with JSON: {{"site": "<label>"}}"""


def render(snap, info, hints=None):
    """Prompt text for an information level.  hints: {label: dict(center_q, r_q, J)} from the
    uncertainty estimator (only for info='uncertainty')."""
    if info not in INFO_LEVELS:
        raise ValueError(info)
    rows = []
    for s in snap["sites"]:
        svc = service_ms(s["svc_idle_ms"], snap["klass"], s["last_cpu"], s["load_k"])
        row = "- %s: network RTT %.1f ms, service time %.1f ms at reported load, reported CPU %.0f%%, reported queue %d" % (
            s["label"], s["rtt_ms"], svc, s["last_cpu"], s["queue"])
        if info in ("temporal", "uncertainty"):
            row += ", report age %.1f s, report interval %.0f s, last queues [%s], last CPU [%s]%%" % (
                s["age_s"], s["interval_s"], ", ".join(str(v) for v in s["hist_queue"][-4:]),
                ", ".join("%.0f" % v for v in s["hist_cpu"][-4:]))
        if info == "uncertainty" and hints and s["label"] in hints:
            h = hints[s["label"]]
            row += ", estimated queue now %.1f +/- %.1f, expected penalised completion %.0f ms" % (
                h["center_q"], h["r_q"], h["J"])
        rows.append(row)
    return PROMPT_HEAD.format(klass=snap["klass"], deadline=snap["deadline_ms"], table="\n".join(rows))


def parse_choice(text, labels=LABELS):
    """Strict parse: one JSON object with key 'site' naming an offered label.  Returns (label|None, reason)."""
    try:
        obj = json.loads((text or "").strip())
    except ValueError:
        return None, "invalid_json"
    if not isinstance(obj, dict) or "site" not in obj:
        return None, "missing_site"
    lab = str(obj["site"]).strip().upper()
    if lab not in labels:
        return None, "unknown_label"
    return lab, "ok"
