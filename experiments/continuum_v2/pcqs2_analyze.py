"""P-CQS v2 analysis, frozen with the protocol BEFORE collection (CONTINUUM_V2_PCQS2_PROTOCOL.md §4-§7, §10).
Run with the project venv:  .venv/bin/python experiments/continuum_v2/pcqs2_analyze.py --session PCQS2-S20261222

Sign convention (correction registered before collection, protocol §10): every contrast is J[a] - J[b] in ms;
C1 = count_mix@0.25 - work_age@0.25, C2 = count_mix@1 - work_age@1, C3 = C1 - C2, C4 = count_cls@0.25 - work_age@0.25.
POSITIVE C1/C2/C4 = the work telemetry gives LOWER cost (advantage of work).  Criterion (c): C1 or C2 >= +1 ms.
Unit = run.  Condition estimates use the 3 screen runs; SD for sizing pools dev+screen runs within condition.
"""
import argparse
import glob
import gzip
import hashlib
import json
import math
import os
import statistics
import sys

from scipy import stats

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
from experiments.continuum_v2 import pcqs2 as P  # noqa: E402
from experiments.continuum_v2.pcqs2_run import SVC_CAL  # noqa: E402

SITE_OF = {"mist-ros": "mist", "fog-jetson": "fog"}
CLASSES = ("all", "low", "medium")
PRIMARY = ("C1", "C2", "C3", "C4")
DELTA_MS, ADV_MS, G_MIN_MS, INSTR_MAX_MS, EQ_MARGIN = 2.0, 1.0, 5.0, 3.0, 1.0


def load(session):
    out = []
    for f in sorted(glob.glob(os.path.join(ROOT, "data/continuum_v2/pcqs2", session, "*.json.gz"))):
        with gzip.open(f, "rt") as g:
            out.append(json.load(g))
    return out


def probe_rows(rec):
    by = {}
    for p in rec["probes"]:
        by.setdefault(p["j"], {})[p["site"]] = p
    rows, failed = [], 0
    for j, d in sorted(by.items()):
        if set(d) != set(P.SITES) or not all(x["ok"] for x in d.values()):
            failed += 1
            continue
        k = d[P.SITES[0]]["klass"]
        rows.append(dict(t_ctl=min(x["t_send"] for x in d.values()), klass=k,
                         J={s: P.J((x["t_recv"] - x["t_send"]) * 1e3, k) for s, x in d.items()}))
    return rows, failed


def streams(rec):
    st = {s: [] for s in P.SITES}
    for m in rec["telemetry"]:
        s = SITE_OF.get(m.get("node"))
        if s and "q_n" in m:
            st[s].append(m)
    for s in st:
        st[s].sort(key=lambda m: m["seq"])
    return st


def svc_from(recs):
    """Mean execution per site x class (and over the observed mix) from background requests of `recs`."""
    out = {}
    for s in P.SITES:
        x = [r for rec in recs for r in rec["background"] if r["site"] == s and r["ok"]]
        out[s] = {k: statistics.mean(r["exec_ms"] for r in x if r["klass"] == k) for k in ("low", "medium")}
        out[s]["mix"] = statistics.mean(r["exec_ms"] for r in x)
    return out


def contrasts(rows, t_eq):
    out = {}
    for cls in CLASSES:
        rr = [r for r in rows if cls == "all" or r["klass"] == cls]

        def m(a, b):
            d = [r[a] - r[b] for r in rr if a in r and b in r]
            return statistics.mean(d) if d else None
        c = dict(C1=m("count_mix@0.25", "work_age@0.25"), C2=m("count_mix@1", "work_age@1"),
                 C4=m("count_cls@0.25", "work_age@0.25"), H2=m("count_cls@0.25", "count_mix@0.25"),
                 H5=m("work_age@1", "count_mix@%g" % t_eq), n_probes=len(rr))
        c["C3"] = None if c["C1"] is None or c["C2"] is None else c["C1"] - c["C2"]
        keys = sorted({k for r in rr for k in r if "@" in k or k.startswith("fixed:")})
        c["levels"] = {k: statistics.mean(r[k] for r in rr if k in r) for k in keys}
        out[cls] = c
    return out


def wait_error(rec, st):
    """Estimate quality on background requests: last queue read (device clock) before the request reached the
    worker, against the realised wait (receive -> child start)."""
    out = {}
    for s in P.SITES:
        tel = sorted(st[s], key=lambda m: m["q_ts"])
        ts = [m["q_ts"] for m in tel]
        import bisect
        err = {"work": [], "count_svc": []}
        for r in rec["background"]:
            if r["site"] != s or not r["ok"] or r.get("t_worker_recv") is None or r.get("wait_ms") is None:
                continue
            j = bisect.bisect_right(ts, r["t_worker_recv"]) - 1
            if j < 0:
                continue
            m = tel[j]
            if "q_wnext_ms" in m:
                err["work"].append(m["q_wnext_ms"] - r["wait_ms"])
            err["count_svc"].append(m["q_n"] * (m.get("q_svc_ms") or 0.0) - r["wait_ms"])
        out[s] = {k: dict(mae=statistics.mean(abs(e) for e in v), bias=statistics.mean(v), n=len(v))
                  for k, v in err.items() if v}
    return out


def analyse_run(rec, svc):
    rows0, failed = probe_rows(rec)
    st = streams(rec)
    w = rec["run"]["warmup_s"]
    rows0 = [r for r in rows0 if r["t_ctl"] - rec["t0_ctl"] >= w - 1e-6]
    allmsgs = st["mist"] + st["fog"]
    bm = P.byte_matched_interval(allmsgs)
    t_eq = bm["interval_count_s"]
    rates = sorted({0.25, 1.0, t_eq})
    rtt = {s: rec["clocks"][s]["rtt_ms"] for s in P.SITES}
    off = {s: rec["clocks"][s]["offset_s"] for s in P.SITES}
    rows, missing = P.evaluate(rows0, st, rtt, svc, rates=tuple(rates), offset=off)
    g = P.switching_gain(rows) if rows else None
    return dict(name=rec["name"], phase=rec["run"]["phase"], load=rec["run"]["load"], hetero=rec["run"]["hetero"],
                seed=rec["run"]["seed"], probes_ok=len(rows0), probes_failed=failed, probes_no_telemetry=missing,
                t_eq=t_eq, bytes=bm, G=g, contrasts=contrasts(rows, t_eq), wait_error=wait_error(rec, st),
                checks=rec["checks"], clocks=rec["clocks"])


def tci(x, level=0.95):
    n = len(x)
    m = statistics.mean(x)
    if n < 2:
        return dict(mean=m, n=n)
    sd = statistics.stdev(x)
    q = stats.t.ppf(0.5 + level / 2, n - 1)
    p = 2 * stats.t.sf(abs(m) / (sd / math.sqrt(n)), n - 1) if sd > 0 else (0.0 if m != 0 else 1.0)
    return dict(mean=m, sd=sd, n=n, lo=m - q * sd / math.sqrt(n), hi=m + q * sd / math.sqrt(n), p=p)


def holm(ps):
    order = sorted(range(len(ps)), key=lambda i: ps[i])
    adj, run = [None] * len(ps), 0.0
    for r, i in enumerate(order):
        run = max(run, min(1.0, (len(ps) - r) * ps[i]))
        adj[i] = run
    return adj


def instrumentation(recs):
    rows = {}
    for rec in recs:
        pair, cond = rec["run"]["pair"], rec["run"]["detail"]
        for s in P.SITES:
            for k in ("low", "medium"):
                x = [r for r in rec["background"] if r["site"] == s and r["klass"] == k and r["ok"]]
                rows.setdefault((pair, s, k), {})[cond] = dict(
                    client=statistics.mean((r["t_recv"] - r["t_send"]) * 1e3 for r in x),
                    wait=statistics.mean(r["wait_ms"] for r in x), exec=statistics.mean(r["exec_ms"] for r in x))
        rows.setdefault(("cost", pair), {})[cond] = dict(
            agent_cpu={s: rec["agent_summary"][s]["agent_cpu_s"] / rec["agent_summary"][s]["wall_s"] for s in P.SITES},
            worker_cpu=rec["worker_cpu_per_s"],
            bytes_per_msg={s: rec["agent_summary"][s]["agent_summary"].get("bytes_out", 0) /
                           max(1, rec["agent_summary"][s]["agent_summary"]["sent"]) for s in P.SITES},
            est_us={s: statistics.median([m["q_est_us"] for m in rec["telemetry"]
                                          if m.get("node") == P_NODE[s] and "q_est_us" in m] or [float("nan")])
                    for s in P.SITES})
    deltas = {}
    for key, v in rows.items():
        if key[0] == "cost" or set(v) != {"on", "off"}:
            continue
        for metric in ("client", "wait", "exec"):
            deltas.setdefault((key[1], key[2], metric), []).append(v["on"][metric] - v["off"][metric])
    out = dict(per_site_class={"%s/%s/%s" % k: tci(v) for k, v in deltas.items()},
               client_delta_all=tci([d for (s, k, m), v in deltas.items() if m == "client" for d in v]),
               costs={str(k[1]): v for k, v in rows.items() if k[0] == "cost"})
    return out


P_NODE = {"mist": "mist-ros", "fog": "fog-jetson"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--session", default="PCQS2-S20261222")
    a = ap.parse_args()
    recs = load(a.session)
    main_recs = [r for r in recs if r["run"]["phase"] in ("dev", "screen")]
    instr = [r for r in recs if r["run"]["phase"] == "instr"]
    dev = [r for r in main_recs if r["run"]["phase"] == "dev"]
    svc_prior = {s: dict(SVC_CAL[s], mix=(SVC_CAL[s]["low"] + SVC_CAL[s]["medium"]) / 2) for s in P.SITES}
    svc_dev = svc_from(dev) if dev else svc_prior
    runs = [analyse_run(r, svc_prior if r["run"]["phase"] == "dev" else svc_dev) for r in main_recs]
    # development selections (dev runs only)
    devrows = [x for x in runs if x["phase"] == "dev"]
    sel = {}
    if devrows:
        lv = lambda k: statistics.mean(x["contrasts"]["all"]["levels"][k] for x in devrows)  # noqa: E731
        sel = dict(best_immediate_conventional=min(("count_cls@0.25", "count_mix@0.25"), key=lv),
                   best_fixed=min(("fixed:mist", "fixed:fog"), key=lv),
                   levels={k: lv(k) for k in ("count_cls@0.25", "count_mix@0.25", "work@0.25", "work_age@0.25",
                                              "fixed:mist", "fixed:fog")})
    conds = sorted({(x["load"], x["hetero"]) for x in runs})
    C = {}
    for ld, het in conds:
        scr = [x for x in runs if x["phase"] == "screen" and (x["load"], x["hetero"]) == (ld, het)]
        both = [x for x in runs if (x["load"], x["hetero"]) == (ld, het)]
        key = "rho%g-%s" % (ld, het)
        e = {}
        for cls in CLASSES:
            e[cls] = {c: tci([x["contrasts"][cls][c] for x in scr if x["contrasts"][cls][c] is not None])
                      for c in PRIMARY + ("H2", "H5") if any(x["contrasts"][cls][c] is not None for x in scr)}
        ps = [e["all"][c].get("p", 1.0) for c in PRIMARY]
        for c, pa in zip(PRIMARY, holm(ps)):
            e["all"][c]["p_holm"] = pa
        tost = {c: tci([x["contrasts"]["all"][c] for x in scr], level=0.90) for c in ("C1", "C2", "C4")}
        sd_pool = {}
        for c in ("C1", "C2", "C3"):
            v = [x["contrasts"]["all"][c] for x in both if x["contrasts"]["all"][c] is not None]
            sd_pool[c] = statistics.stdev(v) if len(v) > 1 else None
        C[key] = dict(estimates=e, tost90=tost, sd_dev_screen=sd_pool,
                      G=tci([x["G"]["G"] for x in scr if x["G"]]),
                      share_best_not_const=tci([x["G"]["share_best_not_const"] for x in scr if x["G"]]),
                      n_screen=len(scr), n_dev=len(both) - len(scr))
    ins = instrumentation(instr) if instr else None
    # hypotheses
    H = {}
    k1 = C.get("rho0.8-pi_heavy")
    if k1:
        lo = [k1["estimates"][c]["C1"].get("lo") for c in ("low", "medium")]
        H["H1"] = dict(C1_low=k1["estimates"]["low"]["C1"], C1_medium=k1["estimates"]["medium"]["C1"],
                       supported=all(x is not None and x > 0 for x in lo))
    H["H2"] = {k: dict(low=v["estimates"]["low"].get("H2"), medium=v["estimates"]["medium"].get("H2"),
                       low_positive=(v["estimates"]["low"].get("H2", {}).get("lo") or -1) > 0) for k, v in C.items()}
    H["H3"] = {k: dict(C3=v["estimates"]["all"]["C3"],
                       verdict=("interaction<0 (consistent with H3)" if v["estimates"]["all"]["C3"].get("hi", 1) < 0
                                else "interaction>0 (review's hypothesis)" if v["estimates"]["all"]["C3"].get("lo", -1) > 0
                                else "inconclusive")) for k, v in C.items()}
    k4 = C.get("rho0.5-balanced")
    if k4:
        H["H4"] = dict(tost90=k4["tost90"], equivalent=all(
            t.get("lo") is not None and t["lo"] > -EQ_MARGIN and t["hi"] < EQ_MARGIN for t in k4["tost90"].values()))
    H["H5"] = {k: v["estimates"]["all"].get("H5") for k, v in C.items()}
    H["H6"] = "not testable in the approved plan (all runs use 1 slot); smoke-test evidence only"
    # criteria (sign: advantage of work = C >= +1 ms)
    sds = [v["sd_dev_screen"][c] for v in C.values() for c in ("C1", "C2", "C3") if v["sd_dev_screen"][c]]
    sd_max = max(sds) if sds else None
    n_req = P.n_runs(sd_max, DELTA_MS) if sd_max else None
    crit = dict(
        a_instrumentation=None if ins is None else dict(client_delta=ins["client_delta_all"],
                                                        passed=ins["client_delta_all"]["mean"] < INSTR_MAX_MS),
        b_opportunity=dict(G={k: v["G"]["mean"] for k, v in C.items()},
                           passed=any(v["G"]["mean"] >= G_MIN_MS for v in C.values())),
        c_work_advantage=dict(C1={k: v["estimates"]["all"]["C1"]["mean"] for k, v in C.items()},
                              C2={k: v["estimates"]["all"]["C2"]["mean"] for k, v in C.items()},
                              passed=any(v["estimates"]["all"]["C1"]["mean"] >= ADV_MS or
                                         v["estimates"]["all"]["C2"]["mean"] >= ADV_MS for v in C.values())),
        d_sizing=dict(sd_max=sd_max, n_capped_raw=n_req, passed=bool(n_req) and n_req[1] <= 10))
    crit["advance"] = all(v["passed"] for k, v in crit.items() if isinstance(v, dict) and v is not None)
    out = dict(session=a.session, n_runs=dict(main=len(main_recs), instr=len(instr)), svc_dev=svc_dev,
               dev_selection=sel, runs=runs, conditions=C, instrumentation=ins, hypotheses=H, criteria=crit,
               analysis_sha=hashlib.sha256(open(__file__, "rb").read()).hexdigest())
    path = os.path.join(ROOT, "analysis/continuum_v2/pcqs2_%s.json" % a.session)
    with open(path, "w") as f:
        json.dump(out, f, indent=1, sort_keys=True, default=str)
    print(json.dumps(crit, indent=1, default=str)[:4000])


if __name__ == "__main__":
    main()
