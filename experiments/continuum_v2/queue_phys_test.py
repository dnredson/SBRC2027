"""Physical test of queue telemetry on the deployed sites (Pi 4 = mist, Jetson Nano = fog).  Not a campaign.

Three blocks, per site:
  validation   worker + agent (--worker-port) + an INDEPENDENT observer on the device that samples
               /proc/net/tcp{,6} at 50 Hz and counts sockets of REMOTE clients on the worker port
               (ESTABLISHED or CLOSE_WAIT = requests in the system), without using worker or agent code.
               Same device clock as the agent (q_ts), so no clock offset enters the comparison.
               Also: final q_arr / q_done against the client's own counts of sent / answered requests.
               Load: open-loop Poisson alternating 10 s phases at 0.5x and 1.4x the slot capacity.
  overhead     agent without queue reads (A), with reads at 4 Hz (B) and 20 Hz (C), order ABC x 3,
               constant Poisson load at 0.5x capacity with the same seed per repetition (paired).
               Metrics: agent CPU/s, worker (parent + pool) CPU/s, service time, client latency.
  equivalence  the PREVIOUS installation (rollback copy) and the new one serve the same 30 deterministic
               requests (ABAB); results must be identical; execution times compared.
Outputs data/continuum_v2/queue_phys/<session>/ (records keep no addresses).
"""
import argparse
import json
import os
import random
import socket
import statistics
import subprocess
import sys
import threading
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
from freshbind.testbed.apps import DEMANDS  # noqa: E402
from freshbind.testbed.common import send_request  # noqa: E402

SITES = {"mist-ros": dict(svc_ms=86.1), "fog-jetson": dict(svc_ms=268.9)}     # medium class, historical
OBSERVER = r'''
import sys, time
port, dur = int(sys.argv[1]), float(sys.argv[2])
hexport = "%04X" % port
def count():
    n = 0
    for path in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            with open(path) as f:
                next(f)
                for line in f:
                    p = line.split()
                    if p[1].endswith(":" + hexport) and p[3] in ("01", "08"):
                        rem = p[2].split(":")[0]
                        if rem not in ("0100007F", "00000000000000000000000001000000",
                                       "0000000000000000FFFF00000100007F"):
                            n += 1
        except IOError:
            pass
    return n
t_end = time.time() + dur
rows = []                                   # kept in memory: no output while the load runs
while time.time() < t_end:
    rows.append("%.4f %d" % (time.time(), count()))
    time.sleep(0.02)
sys.stdout.write("\n".join(rows) + "\n")
sys.stdout.flush()
'''


def inv():
    with open(os.path.join(ROOT, "configs/testbed/inventory.json")) as f:
        return json.load(f)


def ssh_popen(alias, cmd, stdin=None):
    return subprocess.Popen(["ssh", "-o", "BatchMode=yes", "-o", "LogLevel=ERROR", alias, cmd],
                            stdin=subprocess.PIPE if stdin else subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, universal_newlines=True)


def ssh_run(alias, cmd, timeout=60):
    return subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "LogLevel=ERROR", alias, cmd], stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, universal_newlines=True, timeout=timeout).stdout


class UDPSink(threading.Thread):
    def __init__(self, port):
        threading.Thread.__init__(self, daemon=True)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("0.0.0.0", port))
        self.sock.settimeout(0.5)
        self.msgs, self.stop = [], False

    def run(self):
        while not self.stop:
            try:
                data, _ = self.sock.recvfrom(65536)
            except socket.timeout:
                continue
            m = json.loads(data.decode())
            m["recv_ts_ctl"] = time.time()
            self.msgs.append(m)

    def close(self):
        self.stop = True
        self.join(2)
        self.sock.close()


def schedule(duration, base_rate, phases, seed):
    rnd, t, out = random.Random(seed), 0.0, []
    while True:
        rate = base_rate * (phases[int(t // 10) % len(phases)] if phases else 1.0)
        t += rnd.expovariate(rate)
        if t >= duration:
            return out
        out.append(t)


def drive(host, port, times, demand, seed0):
    task, params = DEMANDS[demand]
    recs, threads, t0 = [], [], time.time() + 0.5

    def one(i, at):
        delay = at - time.time()
        if delay > 0:
            time.sleep(delay)
        ts = time.time()
        try:
            r = send_request(host, port, dict(task=task, params=dict(params, seed=seed0 + i), req_id="q%05d" % i),
                             timeout=120)
            recs.append(dict(i=i, t_send=ts, t_recv=time.time(), ok=bool(r and r.get("ok")),
                             exec_ms=r.get("exec_mono_ms"), worker_ms=r.get("worker_mono_ms"),
                             inflight_at_arrival=r.get("inflight_at_arrival")))
        except Exception as exc:
            recs.append(dict(i=i, t_send=ts, t_recv=time.time(), ok=False, error=type(exc).__name__))
    for i, at in enumerate(times):
        th = threading.Thread(target=one, args=(i, t0 + at), daemon=True)
        th.start()
        threads.append(th)
    for th in threads:
        th.join(300)
    return recs


def worker_cpu_s(alias, node):
    out = ssh_run(alias, "ps -eo times,args | grep '[f]reshbind.testbed.worker --node %s'" % node)
    return sum(int(l.split()[0]) for l in out.strip().splitlines() if l.strip())


def start_worker(n, port, slots, repo=None):
    cmd = "cd %s && exec timeout 900 python3 -u -m freshbind.testbed.worker --node %s --port %d --slots %d" % (
        repo or n["repo"], n["name"], port, slots)
    p = ssh_popen(n["ssh"], cmd)
    line = p.stdout.readline()
    if "listening" not in line:
        raise SystemExit("worker did not start on %s" % n["name"])
    return p


def stop_worker(n, p):
    ssh_run(n["ssh"], "pkill -f '[f]reshbind.testbed.worker --node %s'" % n["name"])
    p.wait(30)


def one_run(I, n, slots, duration, rate, phases, seed, agent_args, observe, tport):
    port = n["port"]
    w = start_worker(n, port, slots)
    obs = None
    sink = UDPSink(tport)
    sink.start()
    try:
        if observe:
            obs = ssh_popen(n["ssh"], "python3 -u - %d %f" % (port, duration + 8), stdin=True)
            obs.stdin.write(OBSERVER)
            obs.stdin.close()
        ag = ssh_popen(n["ssh"], "cd %s && exec python3 -u -m freshbind.testbed.agent --node %s --controller %s:%d "
                                 "--duration %f %s" % (n["repo"], n["name"], I["controller_host"], tport,
                                                       duration + 6, agent_args))
        time.sleep(2.0)
        cpu0 = worker_cpu_s(n["ssh"], n["name"])
        t_load0 = time.time()
        recs = drive(n["host"], port, schedule(duration, rate, phases, seed), "medium", seed * 1000)
        load_wall = time.time() - t_load0
        cpu1 = worker_cpu_s(n["ssh"], n["name"])
        out, _ = ag.communicate(timeout=120)
        summary = json.loads(out.strip().splitlines()[-1])
        samples = []
        if obs is not None:
            o, _ = obs.communicate(timeout=120)
            samples = [(float(a), int(b)) for a, b in (l.split() for l in o.strip().splitlines())]
    finally:
        stop_worker(n, w)
        time.sleep(0.5)
        sink.close()
    return dict(requests=recs, telemetry=sink.msgs, observer=samples, agent_summary=summary,
                worker_cpu_s=cpu1 - cpu0, load_wall_s=load_wall)


def nearest(samples, t):
    lo, hi = 0, len(samples) - 1
    while lo < hi:
        mid = (lo + hi) // 2
        if samples[mid][0] < t:
            lo = mid + 1
        else:
            hi = mid
    cands = [samples[k] for k in (lo - 1, lo) if 0 <= k < len(samples)]
    return min(cands, key=lambda s: abs(s[0] - t))


def validate(run):
    obs, msgs = run["observer"], [m for m in run["telemetry"] if "q_n" in m]
    msgs.sort(key=lambda m: m["q_ts"])
    diffs, win = [], []
    for k, m in enumerate(msgs):
        s = nearest(obs, m["q_ts"])
        if abs(s[0] - m["q_ts"]) <= 0.015:
            diffs.append(m["q_n"] - s[1])
        if k:
            a, b = msgs[k - 1]["q_ts"], m["q_ts"]
            seg = [c for t, c in obs if a <= t <= b]
            if seg:
                win.append((m["q_mean"], sum(seg) / len(seg), m["q_peak"], max(seg)))
    reqs = run["requests"]
    last = msgs[-1] if msgs else {}
    absd = [abs(d) for d in diffs]
    corr = None
    if len(win) > 2:
        xs, ys = [w[0] for w in win], [w[1] for w in win]
        mx, my = statistics.mean(xs), statistics.mean(ys)
        sx = sum((x - mx) ** 2 for x in xs) ** 0.5
        sy = sum((y - my) ** 2 for y in ys) ** 0.5
        corr = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / (sx * sy) if sx and sy else None
    return dict(
        messages_with_queue=len(msgs), q_err_max=max((m.get("q_err", 0) for m in msgs), default=None),
        instantaneous=dict(n=len(diffs), exact=sum(d == 0 for d in diffs) / max(1, len(diffs)),
                           within1=sum(a <= 1 for a in absd) / max(1, len(absd)),
                           mae=statistics.mean(absd) if absd else None, bias=statistics.mean(diffs) if diffs else None,
                           observed_max=max((c for _, c in obs), default=None),
                           reported_max=max((m["q_n"] for m in msgs), default=None)),
        window=dict(n=len(win), mean_abs_err=statistics.mean(abs(a - b) for a, b, _, _ in win) if win else None,
                    corr_mean=corr, peak_exact=sum(p == q for _, _, p, q in win) / max(1, len(win)),
                    peak_abs_err=statistics.mean(abs(p - q) for _, _, p, q in win) if win else None),
        counts=dict(client_sent=len(reqs), client_answered=sum(r["ok"] for r in reqs),
                    agent_last_q_arr=last.get("q_arr"), agent_last_q_done=last.get("q_done")))


def equivalence(I, n, seeds=30):
    task, params = DEMANDS["medium"]
    res = {}
    for label, repo in (("old", n["repo"] + ".rollback-20261222"), ("new", n["repo"]),
                        ("old2", n["repo"] + ".rollback-20261222"), ("new2", n["repo"])):
        w = start_worker(n, n["port"], 1, repo)
        try:
            out = []
            for s in range(seeds):
                r = send_request(n["host"], n["port"], dict(task=task, params=dict(params, seed=7000 + s)), timeout=60)
                out.append((r["result"], r["exec_mono_ms"]))
            res[label] = out
        finally:
            stop_worker(n, w)
    same = all(res["old"][k][0] == res[x][k][0] for x in ("new", "old2", "new2") for k in range(seeds))
    med = {k: statistics.median(e for _, e in v) for k, v in res.items()}
    return dict(results_identical=same, exec_ms_median=med, n=seeds)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--session", default="S20261222")
    ap.add_argument("--blocks", default="validation,overhead,equivalence")
    ap.add_argument("--sites", default="mist-ros,fog-jetson")
    a = ap.parse_args()
    I = inv()
    nodes = {n["name"]: n for n in I["nodes"]}
    tport = I["ports"]["telemetry"]
    out = os.path.join(ROOT, "data/continuum_v2/queue_phys", a.session)
    os.makedirs(out, exist_ok=True)
    summary = {}
    for site in a.sites.split(","):
        n = dict(nodes[site])
        cap1 = 1000.0 / SITES[site]["svc_ms"]
        S = summary.setdefault(site, {})
        if "validation" in a.blocks:
            for slots in (1, n["ncpu"]):
                run = one_run(I, n, slots, 90, cap1 * slots, [0.5, 1.4], 11 + slots, "--interval 1 --sample-hz 4 "
                              "--worker-port %d" % n["port"], True, tport)
                S["validation_slots%d" % slots] = v = validate(run)
                json.dump(run, open(os.path.join(out, "%s-validation-slots%d.json" % (site, slots)), "w"))
                print(site, "validation slots", slots, json.dumps(v), flush=True)
        if "overhead" in a.blocks:
            conds = dict(A="--interval 1 --sample-hz 4", B="--interval 1 --sample-hz 4 --worker-port %d" % n["port"],
                         C="--interval 1 --sample-hz 20 --worker-port %d" % n["port"])
            rows = []
            for rep in range(3):
                for c in "ABC":
                    run = one_run(I, n, n["ncpu"], 45, 0.5 * cap1 * n["ncpu"], None, 100 + rep, conds[c], False, tport)
                    ok = [r for r in run["requests"] if r["ok"]]
                    row = dict(cond=c, rep=rep, agent_cpu_per_s=run["agent_summary"]["agent_cpu_s"] /
                               run["agent_summary"]["wall_s"], worker_cpu_per_s=run["worker_cpu_s"] / run["load_wall_s"],
                               exec_ms_median=statistics.median(r["exec_ms"] for r in ok),
                               client_ms_median=statistics.median((r["t_recv"] - r["t_send"]) * 1e3 for r in ok),
                               client_ms_p95=sorted((r["t_recv"] - r["t_send"]) * 1e3 for r in ok)[int(.95 * (len(ok) - 1))],
                               n=len(ok), failed=len(run["requests"]) - len(ok),
                               queue_msgs=sum("q_n" in m for m in run["telemetry"]))
                    rows.append(row)
                    print(site, "overhead", json.dumps(row), flush=True)
            S["overhead"] = rows
        if "equivalence" in a.blocks:
            S["equivalence"] = e = equivalence(I, n)
            print(site, "equivalence", json.dumps(e), flush=True)
        with open(os.path.join(out, "summary.json"), "w") as f:
            json.dump(summary, f, indent=1, sort_keys=True)


if __name__ == "__main__":
    main()
