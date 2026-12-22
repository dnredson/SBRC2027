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
from freshbind.testbed.common import parse_cpus, wall  # noqa: E402
from freshbind.testbed import e05_profiles  # noqa: E402
from freshbind.testbed import e06b_profiles  # noqa: E402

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


def make_trace_e05(profile, intensity, seed, duration):
    """Validated E0.5 schedules (mean within 0.005 of nominal), as percentages."""
    return [round(100.0 * v, 2) for v in e05_profiles.schedule(profile, intensity / 100.0, seed, int(math.ceil(duration)))]


def make_trace_e06b(dynamics, level, amp_pp, seed, device, duration):
    """E0.6b schedule family (device-dependent seeds) as percentages; new seeds give new traces."""
    return [round(100.0 * v, 2) for v in e06b_profiles.schedule(dynamics, level, amp_pp, seed, device,
                                                                  seconds=int(math.ceil(duration)))]


def _pinned_burner(core, trace, t0, stop_at, parent=None):
    """E0.2/E0.5 mechanism: pinned to one core, 50 ms duty slices.  Self-terminating: stops at stop_at
    (wall clock) and, if `parent` is given, as soon as the parent loadgen process is gone (e.g. the SSH
    session that started it was lost), so load never outlives its controller."""
    if core is not None and hasattr(os, "sched_setaffinity"):
        os.sched_setaffinity(0, {core})
    while True:
        now = time.monotonic()
        wall_now = time.time()
        if wall_now >= stop_at:
            return
        if parent:                     # loadgen pid passed explicitly (works with fork and forkserver)
            try:
                os.kill(parent, 0)
            except ProcessLookupError:
                return
        idx = min(max(0, int(wall_now - t0)), len(trace) - 1)
        end = now + 0.05 * trace[idx] / 100.0
        while time.monotonic() < end:
            pass
        rest = now + 0.05 - time.monotonic()
        if rest > 0:
            time.sleep(rest)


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
    parser.add_argument("--profile", choices=PROFILES + e06b_profiles.DYNAMICS, required=True,
                        help="v0/e05 profile, or an E0.6b dynamics with --generator e06b")
    parser.add_argument("--intensity", type=float, required=True, help="mean level (%%)")
    parser.add_argument("--amp-pp", type=float, default=18.0, help="e06b generator: amplitude (pp)")
    parser.add_argument("--device", default="", help="e06b generator: device label mixed into the seed")
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--duration", type=float, required=True)
    parser.add_argument("--procs", type=int, default=os.cpu_count())
    parser.add_argument("--start-at", type=float, default=0.0, help="wall-clock start (0 = now)")
    parser.add_argument("--emit-trace", action="store_true")
    parser.add_argument("--generator", choices=("v0", "e05", "e06b", "step"), default="v0",
                        help="v0: provisional profiles; e05: validated E0.5 schedules + pinned burners; "
                             "e06b: E0.6b schedule family + pinned burners")
    parser.add_argument("--cpus", default="", help="cores to load (e05 generator); default all in affinity")
    parser.add_argument("--max-full-load-s", type=float, default=60.0, help="step generator: cap at 100%%")
    args = parser.parse_args()
    if args.generator == "step":
        # calibration: stationary level; full load is capped (bench safety, registered protocol)
        if args.intensity >= 100.0 and args.duration > args.max_full_load_s:
            parser.error("full load limited to %.0f s" % args.max_full_load_s)
        trace = [round(min(100.0, max(0.0, args.intensity)), 2)] * int(math.ceil(args.duration))
    elif args.generator == "e05":
        trace = make_trace_e05(args.profile, args.intensity, args.seed, args.duration)
    elif args.generator == "e06b":
        trace = make_trace_e06b(args.profile, args.intensity / 100.0, args.amp_pp, args.seed, args.device,
                                args.duration)
    else:
        trace = make_trace(args.profile, args.intensity, args.seed, args.duration)
    if args.emit_trace:
        print(json.dumps(dict(profile=args.profile, intensity=args.intensity, seed=args.seed, generator=args.generator,
                          amp_pp=args.amp_pp, device=args.device, trace=trace)))
        return
    t0 = args.start_at or wall()
    while wall() < t0:
        time.sleep(min(0.05, t0 - wall()))
    if args.generator in ("e05", "e06b", "step"):
        cores = parse_cpus(args.cpus) or sorted(os.sched_getaffinity(0))
        guard = os.getpid() if args.generator == "step" else None
        procs = [mp.Process(target=_pinned_burner, args=(c, trace, t0, t0 + args.duration, guard)) for c in cores]
    else:
        procs = [mp.Process(target=_burner, args=(trace, t0, t0 + args.duration)) for _ in range(args.procs)]
    for p in procs:
        p.start()
    for p in procs:
        p.join()
    print(json.dumps(dict(loadgen="done", t0=t0, profile=args.profile, intensity=args.intensity, seed=args.seed,
                          generator=args.generator)),
          flush=True)


if __name__ == "__main__":
    main()
