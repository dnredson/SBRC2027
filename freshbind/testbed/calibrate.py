"""Calibration and smoke measurements (Frente E).  Python >= 3.6, stdlib only.

  node   (run ON the node, nothing else running): task service times per demand,
         throughput vs concurrency, temperature/frequency/throttling before and
         after, monitoring-agent overhead, portable-model load and inference
         latency (warm-up, repetitions, p50/p95/p99; load timed separately).
  net    (run on the controller host against a worker): TCP RTT and NTP-style
         clock-offset estimates (offset = ((t2-t1)+(t3-t4))/2, min-RTT filtered).
Results are printed as one JSON document (redirect to a file on the desktop).
"""
import argparse
import gc
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..")
sys.path.insert(0, ROOT)
from freshbind.testbed.apps import DEMANDS, run_task  # noqa: E402
from freshbind.testbed.common import (host_info, read_freq_khz, read_temperature_c, read_throttled,  # noqa: E402
                                      send_request, parse_hostport)


def pct(values):
    v = sorted(values)
    if not v:
        return {}

    def q(p):
        k = (len(v) - 1) * p
        lo = int(k)
        hi = min(lo + 1, len(v) - 1)
        return v[lo] + (v[hi] - v[lo]) * (k - lo)
    return dict(n=len(v), p50=q(.5), p95=q(.95), p99=q(.99), mean=sum(v) / len(v), min=v[0], max=v[-1])


def sensors():
    return dict(t=time.time(), temp_c=read_temperature_c(), freq_khz=read_freq_khz(), throttled=read_throttled())


def _timed(task, params):
    t0 = time.perf_counter()
    run_task(task, params)
    return time.perf_counter() - t0


def task_times(reps):
    out = {}
    for name, (task, params) in sorted(DEMANDS.items()):
        _timed(task, dict(params, seed=0))  # warm-up
        out[name] = pct([_timed(task, dict(params, seed=i + 1)) for i in range(reps)])
    unit = dict(iterations=2000000)
    _timed("synthetic", unit)
    out["synthetic_2M"] = pct([_timed("synthetic", unit) for _ in range(reps)])
    return out


def throughput(demand, seconds, max_workers):
    task, params = DEMANDS[demand]
    res = {}
    levels = sorted(set([1, 2, max(1, max_workers // 2), max_workers]))
    for w in levels:
        with ProcessPoolExecutor(w) as pool:
            list(pool.map(_timed, [task] * w, [dict(params, seed=0)] * w))  # warm
            t0, done, i = time.perf_counter(), 0, 0
            futs = [pool.submit(_timed, task, dict(params, seed=j)) for j in range(w)]
            i = w
            lat = []
            while futs:
                f = futs.pop(0)
                lat.append(f.result())
                done += 1
                if time.perf_counter() - t0 < seconds:
                    futs.append(pool.submit(_timed, task, dict(params, seed=i)))
                    i += 1
            elapsed = time.perf_counter() - t0
        res[str(w)] = dict(tasks=done, elapsed_s=elapsed, tasks_per_s=done / elapsed, service=pct(lat))
    return res


def agent_overhead(seconds, interval, sample_hz):
    """Run the agent against a local black-hole UDP port and read its CPU time."""
    cmd = [sys.executable, os.path.join(HERE, "agent.py"), "--node", "calib", "--controller", "127.0.0.1:9",
           "--interval", str(interval), "--sample-hz", str(sample_hz), "--duration", str(seconds)]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, universal_newlines=True)
    out, _ = p.communicate()
    summary = json.loads(out.strip().splitlines()[-1])
    return dict(interval_s=interval, sample_hz=sample_hz, wall_s=summary["wall_s"], cpu_s=summary["agent_cpu_s"],
                cpu_pct_of_one_core=100.0 * summary["agent_cpu_s"] / summary["wall_s"],
                messages=summary["agent_summary"])


def inference(model_dir, reps, warmup):
    """Frozen E0.5 models (portable JSON): load time and per-call latency, separately."""
    from freshbind.frozen import E05_MODELS, load
    import random
    rnd = random.Random(2027)
    nan = float("nan")
    samples = [dict(age_s=rnd.uniform(0, 30), last_cpu=rnd.uniform(0, 100), msg_delta1=rnd.uniform(-30, 30),
                    msg_absdelta_mean=rnd.uniform(0, 30), msg_std=rnd.uniform(0, 30),
                    mean_cpu=rnd.choice([nan, rnd.uniform(0, 100)]), std_cpu=rnd.choice([nan, rnd.uniform(0, 20)]),
                    mean_abs_step=rnd.choice([nan, rnd.uniform(0, 20)]), slope=rnd.choice([nan, rnd.uniform(-5, 5)]),
                    delta_1s=rnd.choice([nan, rnd.uniform(-30, 30)]), delta_5s=rnd.choice([nan, rnd.uniform(-30, 30)]),
                    delta_10s=nan) for _ in range(reps)]
    root = os.path.dirname(os.path.abspath(model_dir))  # .../models
    out = {}
    for name, rel in E05_MODELS:
        path = os.path.join(root, rel)
        if not os.path.exists(path):
            continue
        loads = []
        for _ in range(5):
            t0 = time.perf_counter()
            m = load(path)
            loads.append(time.perf_counter() - t0)
        for i in range(warmup):
            m.predict_one(samples[i % reps])
        gc.collect()
        lat = []
        for s in samples:
            t0 = time.perf_counter()
            m.predict_one(s)
            lat.append((time.perf_counter() - t0) * 1e6)
        out[name] = dict(file=rel, bytes=os.path.getsize(path), load_ms=pct([x * 1e3 for x in loads]),
                         infer_us=pct(lat))
    return out


def inference_only(args):
    print(json.dumps(dict(kind="inference-calibration", info=host_info(), sensors_before=sensors(),
                          inference=inference(args.model_dir, args.inf_reps, args.inf_warmup),
                          sensors_end=sensors()), indent=1))


def node(args):
    doc = dict(kind="node-calibration", info=host_info(), sensors_before=sensors())
    doc["task_times_s"] = task_times(args.reps)
    doc["sensors_after_tasks"] = sensors()
    doc["throughput"] = {d: throughput(d, args.tp_seconds, os.cpu_count()) for d in args.tp_demands}
    doc["sensors_after_throughput"] = sensors()
    doc["agent_overhead"] = [agent_overhead(args.agent_seconds, iv, 4.0) for iv in (1.0, 5.0)]
    doc["inference"] = inference(args.model_dir, args.inf_reps, args.inf_warmup)
    doc["sensors_end"] = sensors()
    try:
        p = subprocess.Popen(["timedatectl", "show"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             universal_newlines=True)
        doc["timedatectl"] = p.communicate(timeout=5)[0]
    except (OSError, subprocess.TimeoutExpired):
        doc["timedatectl"] = None
    print(json.dumps(doc, indent=1))


def net(args):
    host, port = parse_hostport(args.worker)
    rtts, probes = [], []
    for i in range(args.n):
        t0 = time.perf_counter()
        send_request(host, port, dict(task="echo"))
        rtts.append((time.perf_counter() - t0) * 1e3)
        t1 = time.time()
        r = send_request(host, port, dict(task="clock"))
        t4 = time.time()
        probes.append(((r["t2"] - t1) + (r["t3"] - t4)) / 2.0 * 1e3 if r else None)
        probes[-1] = (probes[-1], (t4 - t1 - (r["t3"] - r["t2"])) * 1e3)
        time.sleep(args.gap)
    best = sorted(probes, key=lambda p: p[1])[:max(1, len(probes) // 10)]
    print(json.dumps(dict(kind="net-calibration", worker=args.worker, tcp_connect_rtt_ms=pct(rtts),
                          clock_offset_ms_all=pct([p[0] for p in probes]),
                          clock_offset_ms_min_rtt_decile=pct([p[0] for p in best]),
                          probe_rtt_ms=pct([p[1] for p in probes])), indent=1))


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd")
    n = sub.add_parser("node")
    n.add_argument("--reps", type=int, default=15)
    n.add_argument("--tp-seconds", type=float, default=10.0)
    n.add_argument("--tp-demands", nargs="*", default=["medium"])
    n.add_argument("--agent-seconds", type=float, default=30.0)
    n.add_argument("--model-dir", default=os.path.join(ROOT, "models", "freshbind-v0"))
    n.add_argument("--inf-reps", type=int, default=2000)
    n.add_argument("--inf-warmup", type=int, default=200)
    i = sub.add_parser("inference")
    i.add_argument("--model-dir", default=os.path.join(ROOT, "models", "freshbind-v0"))
    i.add_argument("--inf-reps", type=int, default=3000)
    i.add_argument("--inf-warmup", type=int, default=300)
    t = sub.add_parser("net")
    t.add_argument("--worker", required=True)
    t.add_argument("--n", type=int, default=200)
    t.add_argument("--gap", type=float, default=0.02)
    args = parser.parse_args()
    {"node": node, "net": net, "inference": inference_only}[args.cmd](args)


if __name__ == "__main__":
    main()
