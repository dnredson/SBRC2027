"""Short physical smoke test of the remaining-work telemetry (authorised 22/12/2026; <= 30 min in total).

NOT a campaign.  Per device (Pi 4, Jetson Nano), real network, LuffyUB only as controller/load generator:
  ABBA pairs, 90 s each, 1 slot, open-loop Poisson at rho = 0.7 with 50/50 low/medium classes, same arrival seed
  inside a pair:  A = worker WITHOUT --queue-detail (conventional telemetry), B = worker WITH --queue-detail.
  One extra B run with slots = ncpu (60 s, rho = 0.7 x slots) checks the multi-slot path.
  Agent: --interval 0.25 --sample-hz 4 --worker-port.
Measures: (1) estimate quality - for every request, the last telemetry read on the device before it was received
(same device clock) predicts its realised wait (receive -> child start): q_wnext_ms (conditional residual), its
naive variant, count x EWMA service (conventional), each raw and drained by the read age; (2) overhead A vs B:
execution time, client latency, agent CPU/s, worker CPU/s, bytes per periodic message, estimator time;
(3) invariants: n_run <= slots, n_run + n_wait = q_n, no failures.
Records keep no addresses.  Output: data/continuum_v2/qd_smoke/<session>/
"""
import argparse
import json
import os
import random
import statistics
import sys
import threading
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
from experiments.continuum_v2.queue_phys_test import UDPSink, inv, ssh_popen, ssh_run, worker_cpu_s  # noqa: E402
from freshbind.continuum import snapshot as S  # noqa: E402
from freshbind.testbed.apps import DEMANDS  # noqa: E402
from freshbind.testbed.common import send_request  # noqa: E402

PROFILE = {"mist-ros": "mist", "fog-jetson": "fog"}
DEADLINE_S = 1700.0


def start_worker(n, slots, detail):
    cmd = "cd %s && exec timeout 600 python3 -u -m freshbind.testbed.worker --node %s --port %d --slots %d%s" % (
        n["repo"], n["name"], n["port"], slots, " --queue-detail" if detail else "")
    p = ssh_popen(n["ssh"], cmd)
    if "listening" not in p.stdout.readline():
        raise SystemExit("worker did not start on %s" % n["name"])
    return p


def stop_worker(n, p):
    ssh_run(n["ssh"], "pkill -f '[f]reshbind.testbed.worker --node %s'" % n["name"])
    p.wait(30)


def schedule(duration, rate, seed):
    r, t, out = random.Random(seed), 0.0, []
    while True:
        t += r.expovariate(rate)
        if t >= duration:
            return out
        out.append((t, "low" if r.random() < 0.5 else "medium"))


def drive(host, port, sched, seed0):
    recs, threads, t0 = [], [], time.time() + 0.5

    def one(i, at, k):
        d = at - time.time()
        if d > 0:
            time.sleep(d)
        task, params = DEMANDS[k]
        ts = time.time()
        try:
            r = send_request(host, port, dict(task=task, params=dict(params, seed=seed0 + i), klass=k,
                                              req_id="s%05d" % i), timeout=120)
            recs.append(dict(i=i, klass=k, t_send=ts, t_recv=time.time(), ok=bool(r and r.get("ok")),
                             exec_ms=r.get("exec_mono_ms"), wait_ms=r.get("queue_mono_ms"),
                             t_worker_recv=r.get("t_worker_recv"), ahead=r.get("ahead_at_arrival")))
        except Exception as exc:
            recs.append(dict(i=i, klass=k, t_send=ts, t_recv=time.time(), ok=False, error=type(exc).__name__))
    for i, (at, k) in enumerate(sched):
        th = threading.Thread(target=one, args=(i, t0 + at, k), daemon=True)
        th.start()
        threads.append(th)
    for th in threads:
        th.join(200)
    return recs


def one_run(I, n, slots, detail, duration, rate, seed, tport):
    w = start_worker(n, slots, detail)
    sink = UDPSink(tport)
    sink.start()
    try:
        ag = ssh_popen(n["ssh"], "cd %s && exec python3 -u -m freshbind.testbed.agent --node %s --controller %s:%d "
                                 "--duration %f --interval 0.25 --sample-hz 4 --worker-port %d" % (
                                     n["repo"], n["name"], I["controller_host"], tport, duration + 6, n["port"]))
        time.sleep(2.0)
        c0 = worker_cpu_s(n["ssh"], n["name"])
        t0 = time.time()
        recs = drive(n["host"], n["port"], schedule(duration, rate, seed), seed * 1000)
        wall = time.time() - t0
        c1 = worker_cpu_s(n["ssh"], n["name"])
        out, _ = ag.communicate(timeout=120)
        summ = json.loads(out.strip().splitlines()[-1])
    finally:
        stop_worker(n, w)
        time.sleep(0.5)
        sink.close()
    return dict(slots=slots, detail=detail, seed=seed, rate=rate, duration=duration, requests=recs,
                telemetry=sink.msgs, agent_summary=summ, worker_cpu_s=c1 - c0, load_wall_s=wall)


def quality(run):
    tel = sorted((m for m in run["telemetry"] if "q_ts" in m), key=lambda m: m["q_ts"])
    ts = [m["q_ts"] for m in tel]
    import bisect
    rows = []
    for r in run["requests"]:
        if not r.get("ok") or r.get("t_worker_recv") is None:
            continue
        j = bisect.bisect_right(ts, r["t_worker_recv"]) - 1
        if j < 0:
            continue
        m = tel[j]
        age_ms = (r["t_worker_recv"] - m["q_ts"]) * 1e3
        est = dict(count_svc=m["q_n"] * (m.get("q_svc_ms") or 0.0))
        if "q_wnext_ms" in m:
            est.update(cond=m["q_wnext_ms"], naive=m["q_work_naive_ms"])
        row = dict(actual=r["wait_ms"], age_ms=age_ms, klass=r["klass"])
        for k, v in est.items():
            row[k] = v
            row[k + "_drain"] = max(0.0, v - age_ms)
        rows.append(row)
    out = dict(n=len(rows), age_ms_median=statistics.median(x["age_ms"] for x in rows) if rows else None,
               actual_mean=statistics.mean(x["actual"] for x in rows) if rows else None)
    for k in [k for k in (rows[0] if rows else {}) if k not in ("actual", "age_ms", "klass")]:
        err = [x[k] - x["actual"] for x in rows]
        a = [x["actual"] for x in rows]
        e = [x[k] for x in rows]
        try:
            corr = statistics.correlation(e, a)
        except Exception:
            corr = None
        out[k] = dict(mae=statistics.mean(abs(v) for v in err), bias=statistics.mean(err), corr=corr)
    return out


def overhead(run):
    ok = [r for r in run["requests"] if r["ok"]]
    tel = [m for m in run["telemetry"] if "q_n" in m]
    s = run["agent_summary"]["agent_summary"]
    inv_ok = all(m.get("q_run", 0) <= run["slots"] and (m.get("q_run", m["q_n"] - m["q_wait"]) + m["q_wait"] == m["q_n"])
                 for m in tel)
    est = sorted(m["q_est_us"] for m in tel if "q_est_us" in m)
    return dict(n=len(ok), failed=len(run["requests"]) - len(ok),
                exec_ms_median=statistics.median(r["exec_ms"] for r in ok),
                client_ms_median=statistics.median((r["t_recv"] - r["t_send"]) * 1e3 for r in ok),
                client_ms_p95=sorted((r["t_recv"] - r["t_send"]) * 1e3 for r in ok)[int(.95 * (len(ok) - 1))],
                agent_cpu_per_s=run["agent_summary"]["agent_cpu_s"] / run["agent_summary"]["wall_s"],
                worker_cpu_per_s=run["worker_cpu_s"] / run["load_wall_s"],
                bytes_per_msg=s.get("bytes_out", 0) / max(1, s["sent"]), msgs=len(tel),
                est_us_median=est[len(est) // 2] if est else None, est_us_max=est[-1] if est else None,
                invariants_ok=inv_ok, max_q_run=max([m.get("q_run", 0) for m in tel] or [0]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--session", default="QD-S20261222")
    ap.add_argument("--sites", default="mist-ros,fog-jetson")
    ap.add_argument("--duration", type=float, default=90.0)
    a = ap.parse_args()
    I = inv()
    nodes = {n["name"]: n for n in I["nodes"]}
    tport = I["ports"]["telemetry"]
    out = os.path.join(ROOT, "data/continuum_v2/qd_smoke", a.session)
    os.makedirs(out, exist_ok=True)
    t_start, summary = time.time(), {}
    for site in a.sites.split(","):
        n = nodes[site]
        svc = S.SITE_PROFILES[PROFILE[site]]["svc"]
        rate1 = 0.7 / ((svc["low"] + svc["medium"]) / 2 / 1e3)
        plan = [("A", 1, 0), ("B", 1, 0), ("B", 1, 1), ("A", 1, 1), ("B", n["ncpu"], 2)]
        for k, (cond, slots, pair) in enumerate(plan):
            if time.time() - t_start > 25 * 60:
                print("time budget reached; stopping", flush=True)
                break
            dur = a.duration if slots == 1 else 60.0
            run = one_run(I, n, slots, cond == "B", dur, rate1 * slots, 500 + 10 * pair + (slots > 1), tport)
            row = dict(cond=cond, slots=slots, pair=pair, overhead=overhead(run), quality=quality(run))
            summary.setdefault(site, []).append(row)
            with open(os.path.join(out, "%s-%d-%s-slots%d.json" % (site, k, cond, slots)), "w") as f:
                json.dump(run, f)
            print(site, cond, slots, json.dumps(row["overhead"]), flush=True)
            with open(os.path.join(out, "summary.json"), "w") as f:
                json.dump(summary, f, indent=1, sort_keys=True)
    print("total wall %.1f min" % ((time.time() - t_start) / 60), flush=True)


if __name__ == "__main__":
    main()
