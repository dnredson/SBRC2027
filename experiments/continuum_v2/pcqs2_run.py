"""P-CQS v2 physical execution (protocol reports/CONTINUUM_V2_PCQS2_PROTOCOL.md; plan configs/continuum_v2/pcqs2.plan.json).

Authorised 22/12/2026 (28 runs: dev, screen, instrumentation).  Pi 4 (mist, Wi-Fi) and Jetson Nano (fog, Ethernet)
on the real network; LuffyUB = controller + load generator only (never a destination).  No sudo, no netem, no
artificial delay, no API, no VM, no GPU.

Per run: health check (temperature, throttling, no foreign FreshBind processes) -> workers (1 slot; --queue-detail
unless the instrumentation condition is 'off') -> NTP-style clock/RTT probes -> agents (4 Hz, queue telemetry) ->
background streams (pcqs2.arrival_stream, common seed) + paired decision probes (pcqs2.probe_times; the same
request of the target class to BOTH devices at the same instant) -> teardown -> raw record (gzip JSON, no
addresses) -> abort checks (failures > 1 %, invariant violation, temperature > 80 C, throttling).
Usage: python3 experiments/continuum_v2/pcqs2_run.py --session PCQS2-S20261222 --authorized PCQS2-20261222 \
           --plan-sha <sha>
"""
import argparse
import gzip
import hashlib
import json
import os
import statistics
import sys
import threading
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
from experiments.continuum_v2 import pcqs2 as P  # noqa: E402
from experiments.continuum_v2.queue_phys_test import UDPSink, inv, ssh_popen, ssh_run  # noqa: E402
from freshbind.testbed.apps import DEMANDS  # noqa: E402
from freshbind.testbed.common import send_request  # noqa: E402

NODE = {"mist": "mist-ros", "fog": "fog-jetson"}
# arrival-rate calibration (exec means per class, smoke test QD-S20261222, measured BEFORE this protocol was frozen)
SVC_CAL = {"mist": {"low": 16.1, "medium": 64.8}, "fog": {"low": 54.3, "medium": 205.0}}
TEMP_MAX_C = 80.0
FAIL_MAX = 0.01


def health(n):
    out = ssh_run(n["ssh"], "cat /sys/class/thermal/thermal_zone0/temp; pgrep -fc '[f]reshbind.testbed' || true; "
                            "(vcgencmd get_throttled 2>/dev/null || echo throttled=NA); cat /proc/loadavg", timeout=30)
    lines = out.strip().splitlines()
    return dict(temp_c=int(lines[0]) / 1000.0, freshbind_procs=int(lines[1]), throttled=lines[2].strip(),
                load1=float(lines[3].split()[0]))


def start_worker(n, detail, life_s):
    cmd = "cd %s && exec timeout %d python3 -u -m freshbind.testbed.worker --node %s --port %d --slots 1%s" % (
        n["repo"], int(life_s), n["name"], n["port"], " --queue-detail" if detail else "")
    p = ssh_popen(n["ssh"], cmd)
    if "listening" not in p.stdout.readline():
        raise SystemExit("worker did not start on %s" % n["name"])
    return p


def stop_worker(n, p):
    ssh_run(n["ssh"], "pkill -TERM -f '[f]reshbind.testbed.worker --node %s'" % n["name"])
    try:
        p.wait(30)
    except Exception:
        p.kill()


def clock_probe(n, k=15):
    """offset = device - controller (s), rtt (ms): medians of NTP-style exchanges with the worker."""
    offs, rtts = [], []
    for _ in range(k):
        t1 = time.time()
        r = send_request(n["host"], n["port"], dict(task="clock"), timeout=5)
        t4 = time.time()
        offs.append(((r["t2"] - t1) + (r["t3"] - t4)) / 2.0)
        rtts.append(((t4 - t1) - (r["t3"] - r["t2"])) * 1e3)
        time.sleep(0.05)
    return dict(offset_s=statistics.median(offs), rtt_ms=statistics.median(rtts), rtt_min_ms=min(rtts))


def worker_cpu_s(n):
    out = ssh_run(n["ssh"], "ps -eo times,args 2>/dev/null | grep '[f]reshbind.testbed.worker --node %s'" % n["name"])
    try:
        return sum(int(l.split()[0]) for l in out.strip().splitlines() if l.strip())
    except ValueError:
        return None                                    # old procps (Jetson): not measurable


def fire(host, port, task, params, klass, req_id, out, extra):
    ts = time.time()
    try:
        r = send_request(host, port, dict(task=task, params=params, klass=klass, req_id=req_id), timeout=120)
        out.append(dict(extra, klass=klass, t_send=ts, t_recv=time.time(), ok=bool(r and r.get("ok")),
                        exec_ms=r.get("exec_mono_ms"), wait_ms=r.get("queue_mono_ms"),
                        t_worker_recv=r.get("t_worker_recv"), ahead=r.get("ahead_at_arrival")))
    except Exception as exc:
        out.append(dict(extra, klass=klass, t_send=ts, t_recv=time.time(), ok=False, error=type(exc).__name__))


def drive(nodes, run, total_s):
    """Background streams to each site + paired probes (both sites, same instant) in [warmup, total)."""
    seed = run["seed"]
    bg = {s: P.arrival_stream(seed, s, total_s, run["rho"][s], SVC_CAL[s]) for s in P.SITES}
    probes = [(t, k) for t, k in P.probe_times(seed, total_s, run.get("probe_every_s", 2.0),
                                               run.get("probe_jitter_s", 0.5)) if t >= run["warmup_s"]]
    hashes = dict(bg={s: P.schedule_hash(v) for s, v in bg.items()}, probes=P.schedule_hash(probes))
    events = []
    for s, stream in bg.items():
        for i, (t, k) in enumerate(stream):
            events.append((t, "bg", s, i, k))
    for j, (t, k) in enumerate(probes):
        events.append((t, "probe", None, j, k))
    events.sort(key=lambda e: e[0])
    recs, prec, threads = [], [], []
    t0 = time.time() + 1.0

    def at(t):
        d = t0 + t - time.time()
        if d > 0:
            time.sleep(d)
    for t, kind, s, i, k in events:
        at(t)
        task, params = DEMANDS[k]
        if kind == "bg":
            th = threading.Thread(target=fire, args=(nodes[s]["host"], nodes[s]["port"], task,
                                                     dict(params, seed=seed * 100000 + i), k, "b%s%06d" % (s[0], i),
                                                     recs, dict(site=s, i=i, t_sched=t)), daemon=True)
            th.start()
            threads.append(th)
        else:
            for s2 in P.SITES:              # same instant, both destinations
                th = threading.Thread(target=fire, args=(nodes[s2]["host"], nodes[s2]["port"], task,
                                                         dict(params, seed=7 * 100000 + i), k, "p%s%05d" % (s2[0], i),
                                                         prec, dict(site=s2, j=i, t_sched=t)), daemon=True)
                th.start()
                threads.append(th)
    for th in threads:
        th.join(200)
    return recs, prec, hashes, t0


def one_run(I, nodes, run, tport, detail):
    total = run["warmup_s"] + run["duration_s"]
    pre = {s: health(nodes[s]) for s in P.SITES}
    for s, h in pre.items():
        if h["temp_c"] > TEMP_MAX_C or h["freshbind_procs"] != 0:
            raise SystemExit("ABORT before run: unsafe or busy device %s: %s" % (s, h))
    workers = {s: start_worker(nodes[s], detail, total + 180) for s in P.SITES}
    sink = UDPSink(tport)
    sink.start()
    agents = {}
    try:
        clocks = {s: clock_probe(nodes[s]) for s in P.SITES}
        for s in P.SITES:
            n = nodes[s]
            agents[s] = ssh_popen(n["ssh"], "cd %s && exec python3 -u -m freshbind.testbed.agent --node %s "
                                            "--controller %s:%d --duration %f --interval 0.25 --sample-hz 4 "
                                            "--worker-port %d" % (n["repo"], n["name"], I["controller_host"], tport,
                                                                  total + 12, n["port"]))
        time.sleep(2.5)
        cpu0 = {s: worker_cpu_s(nodes[s]) for s in P.SITES}
        w0 = time.time()
        recs, prec, hashes, t0 = drive(nodes, run, total)
        wall = time.time() - w0
        cpu1 = {s: worker_cpu_s(nodes[s]) for s in P.SITES}
        summ = {}
        for s, a in agents.items():
            out, _ = a.communicate(timeout=180)
            summ[s] = json.loads(out.strip().splitlines()[-1])
    finally:
        for s in P.SITES:
            stop_worker(nodes[s], workers[s])
        time.sleep(0.5)
        sink.close()
    post = {s: health(nodes[s]) for s in P.SITES}
    wcpu = {s: (None if cpu0[s] is None or cpu1[s] is None else (cpu1[s] - cpu0[s]) / wall) for s in P.SITES}
    return dict(run=run, detail=detail, t0_ctl=t0, clocks=clocks, health_pre=pre, health_post=post,
                schedule_hashes=hashes, background=recs, probes=prec, telemetry=sink.msgs, agent_summary=summ,
                worker_cpu_per_s=wcpu, load_wall_s=wall)


def checks(rec):
    bad = []
    allr = rec["background"] + rec["probes"]
    fail = sum(not r["ok"] for r in allr) / max(1, len(allr))
    if fail > FAIL_MAX:
        bad.append("failures %.3f" % fail)
    for m in rec["telemetry"]:
        if "q_run" in m and (m["q_run"] > 1 or m["q_run"] + m["q_wait"] + m.get("q_end", 0) != m["q_n"]):
            bad.append("invariant violation seq %s node %s" % (m.get("seq"), m.get("node")))
            break
        th = m.get("throttled")
        if th not in (None, "") and int(str(th), 16) & 0xF:      # CURRENT under-voltage/throttling bits only
            bad.append("throttled %s on %s" % (th, m.get("node")))
            break
    for s, h in rec["health_post"].items():
        if h["temp_c"] > TEMP_MAX_C:
            bad.append("temperature %.1f on %s" % (h["temp_c"], s))
    return dict(failure_rate=fail, problems=bad)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--session", required=True)
    ap.add_argument("--authorized", default="")
    ap.add_argument("--plan-sha", default="")
    ap.add_argument("--only", type=int, default=-1, help="run a single plan index (debug; recorded)")
    a = ap.parse_args()
    if not a.authorized.startswith("PCQS2-"):
        raise SystemExit("REFUSED: needs --authorized PCQS2-<date>")
    with open(P.PLAN_PATH) as f:
        plan = json.load(f)
    if a.plan_sha != plan["sha256"] or P.make_plan()["sha256"] != plan["sha256"]:
        raise SystemExit("REFUSED: plan hash mismatch")
    I = inv()
    nodes = {s: {n["name"]: n for n in I["nodes"]}[NODE[s]] for s in P.SITES}
    tport = I["ports"]["telemetry"]
    out = os.path.join(ROOT, "data/continuum_v2/pcqs2", a.session)
    os.makedirs(out, exist_ok=True)
    jobs = [("main", k, r, True) for k, r in enumerate(plan["runs"])]
    jobs += [("instr", k, r, r["detail"] == "on") for k, r in enumerate(plan["instrumentation"])]
    log = os.path.join(out, "run_log.jsonl")
    for idx, (block, k, run, detail) in enumerate(jobs):
        if a.only >= 0 and idx != a.only:
            continue
        name = "%02d-%s-%s-r%s-rho%g-%s%s" % (idx, block, run["phase"], run.get("rep", run.get("pair")), run["load"],
                                              run["hetero"], "" if block == "main" else "-" + run["detail"])
        path = os.path.join(out, name + ".json.gz")
        if os.path.exists(path):
            continue
        t_start = time.time()
        rec = one_run(I, nodes, run, tport, detail)
        rec["checks"] = chk = checks(rec)
        rec["name"] = name
        with gzip.open(path, "wt") as f:
            json.dump(rec, f)
        with open(log, "a") as f:
            f.write(json.dumps(dict(idx=idx, name=name, wall_s=time.time() - t_start, checks=chk,
                                    sha256=hashlib.sha256(open(path, "rb").read()).hexdigest(),
                                    temps={s: rec["health_post"][s]["temp_c"] for s in P.SITES})) + "\n")
        print("%s  %.0f s  fail=%.4f  problems=%s  temps=%s" % (name, time.time() - t_start, chk["failure_rate"],
                                                                chk["problems"],
                                                                {s: rec["health_post"][s]["temp_c"] for s in P.SITES}),
              flush=True)
        if chk["problems"]:
            raise SystemExit("ABORT: %s (protocol §7 interruption criterion)" % chk["problems"])


if __name__ == "__main__":
    main()
