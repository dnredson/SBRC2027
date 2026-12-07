"""Background (exogenous) CPU load generator.  Python >= 3.6, stdlib only.

The load trace is a deterministic function of (profile, intensity, seed,
duration): `--emit-trace` writes it without running, so identical exogenous
traces can be replayed across binding strategies being compared.  Each of
`--procs` processes runs a 100 ms duty cycle following the per-second target.

Profiles: stable, periodic, burst, random.  Intensity = mean target load (%)
of the node's capacity assigned to background processes.
"""
import argparse
import json
import math
import multiprocessing as mp
import os
import random
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from freshbind.testbed.common import wall  # noqa: E402

PROFILES = ("stable", "periodic", "burst", "random")


def make_trace(profile, intensity, seed, duration, period_s=60.0):
    rnd = random.Random("%s-%s-%s" % (profile, intensity, seed))
    m = float(intensity)
    out = []
    level = m
    burst_left = 0
    for t in range(int(math.ceil(duration))):
        if profile == "stable":
            v = m
        elif profile == "periodic":
            v = m + min(m, 100 - m) * math.sin(2 * math.pi * t / period_s)
        elif profile == "burst":
            if burst_left <= 0 and rnd.random() < 1.0 / 30:
                burst_left = rnd.randint(3, 12)
            low = max(0.0, m - 0.25 * (100 - m))
            v = 100.0 if burst_left > 0 else low
            burst_left -= 1
        elif profile == "random":
            if t % 5 == 0:
                level = min(100.0, max(0.0, rnd.gauss(m, 25)))
            v = level
        else:
            raise ValueError(profile)
        out.append(round(min(100.0, max(0.0, v)), 2))
    return out


def _burner(trace, t0, stop_at):
    slice_s = 0.1
    while True:
        now = time.time()
        if now >= stop_at:
            return
        idx = min(int(now - t0), len(trace) - 1)
        busy = slice_s * trace[idx] / 100.0
        end_busy = now + busy
        while time.time() < end_busy:
            pass
        rest = slice_s - (time.time() - now)
        if rest > 0:
            time.sleep(rest)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", choices=PROFILES, required=True)
    parser.add_argument("--intensity", type=float, required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--duration", type=float, required=True)
    parser.add_argument("--procs", type=int, default=os.cpu_count())
    parser.add_argument("--start-at", type=float, default=0.0, help="wall-clock start (0 = now)")
    parser.add_argument("--emit-trace", action="store_true")
    args = parser.parse_args()
    trace = make_trace(args.profile, args.intensity, args.seed, args.duration)
    if args.emit_trace:
        print(json.dumps(dict(profile=args.profile, intensity=args.intensity, seed=args.seed, trace=trace)))
        return
    t0 = args.start_at or wall()
    while wall() < t0:
        time.sleep(min(0.05, t0 - wall()))
    procs = [mp.Process(target=_burner, args=(trace, t0, t0 + args.duration)) for _ in range(args.procs)]
    for p in procs:
        p.start()
    for p in procs:
        p.join()
    print(json.dumps(dict(loadgen="done", t0=t0, profile=args.profile, intensity=args.intensity, seed=args.seed)),
          flush=True)


if __name__ == "__main__":
    main()
