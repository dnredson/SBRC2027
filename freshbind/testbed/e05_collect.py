"""E0.5 physical trace collector (runs on the device).  Python >= 3.6, stdlib only.

Mirrors the E0.2 mechanism (one burner process pinned per core, 50 ms duty
slices, /proc/stat sampled every 250 ms) so that only the load schedule
differs from training.  Output goes to stdout only (streamed over SSH to the
desktop): a '#META' JSON line, the E0.2 CSV header and rows, and an '#END'
JSON line.  Nothing is written to the device storage.

Columns: elapsed_s, unix_s, cpu_pct, target_pct, window_s, temperature_c, freq_khz_json
"""
import argparse
import hashlib
import json
import multiprocessing as mp
import os
import platform
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from freshbind.testbed.common import parse_cpus, read_cpu_times, read_temperature_c, read_throttled  # noqa: E402
from freshbind.testbed.e05_profiles import schedule  # noqa: E402


def burn(core, duty, stop):
    if hasattr(os, "sched_setaffinity"):
        os.sched_setaffinity(0, {core})
    while not stop.is_set():
        start = time.monotonic()
        end = start + 0.05 * duty.value
        while time.monotonic() < end:
            pass
        stop.wait(max(0, start + 0.05 - time.monotonic()))


def freqs(cores):
    out = []
    for c in cores:
        try:
            with open("/sys/devices/system/cpu/cpu%d/cpufreq/scaling_cur_freq" % c) as f:
                out.append(int(f.read()))
        except (OSError, ValueError):
            out.append(None)
    return out


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--profile", required=True)
    p.add_argument("--mean", type=float, required=True)
    p.add_argument("--seed", type=int, required=True)
    p.add_argument("--seconds", type=int, default=300)
    p.add_argument("--warmup", type=int, default=60)
    p.add_argument("--cpus", default="", help="core subset (default: all in affinity)")
    p.add_argument("--generator", choices=("e05", "e06b"), default="e05",
                   help="e05: E0.5 schedules (default, unchanged); e06b: E0.6b proposal schedules")
    p.add_argument("--amp", type=float, default=0.0, help="e06b: amplitude in pp")
    p.add_argument("--device", default="", help="e06b: device label (schedules differ per device)")
    a = p.parse_args()
    cores = parse_cpus(a.cpus) or sorted(os.sched_getaffinity(0))
    if a.generator == "e06b":
        from freshbind.testbed.e06b_profiles import schedule as schedule_e06b
        sched = schedule_e06b(a.profile, a.mean, a.amp, a.seed, a.device, a.seconds)
    else:
        sched = schedule(a.profile, a.mean, a.seed, a.seconds)
    meta = dict(kind="%s-trace" % a.generator, generator=a.generator, amp_pp=a.amp, device=a.device,
                profile=a.profile, mean=a.mean, seed=a.seed, seconds=a.seconds, warmup=a.warmup,
                cores=cores, host=platform.node(), platform=platform.platform(), python=platform.python_version(),
                sample_period_s=0.25, schedule_sha256=hashlib.sha256(json.dumps(sched).encode()).hexdigest(),
                schedule_mean=sum(sched) / len(sched), throttled_initial=read_throttled(),
                temperature_initial_c=read_temperature_c(), started_unix=time.time())
    out = sys.stdout
    duty, stop = mp.Value("d", 0.0), mp.Event()
    workers = [mp.Process(target=burn, args=(c, duty, stop)) for c in cores]
    try:
        for w in workers:
            w.start()
        duty.value = a.mean
        time.sleep(a.warmup)
        meta["temperature_after_warmup_c"] = read_temperature_c()
        out.write("#META " + json.dumps(meta) + "\n")
        out.write("elapsed_s,unix_s,cpu_pct,target_pct,window_s,temperature_c,freq_khz_json\n")
        out.flush()
        cpuset = None if not a.cpus else cores
        duty.value = sched[0]
        previous = read_cpu_times(cpuset)
        start = last = time.monotonic()
        for k in range(1, a.seconds * 4 + 1):
            time.sleep(max(0, start + k * 0.25 - time.monotonic()))
            now = time.monotonic()
            current = read_cpu_times(cpuset)
            delta = current[0] - previous[0]
            value = 100 * (1 - (current[1] - previous[1]) / delta) if delta > 0 else float("nan")
            out.write("%.6f,%.6f,%.4f,%.2f,%.6f,%s,\"%s\"\n" % (
                now - start, time.time(), value, 100 * duty.value, now - last,
                read_temperature_c() if k % 4 == 0 else "", json.dumps(freqs(cores)) if k % 4 == 0 else "[]"))
            if k % 40 == 0:
                out.flush()
            previous, last = current, now
            duty.value = sched[min(int(now - start), a.seconds - 1)]
        duty.value = 0
    finally:
        stop.set()
        for w in workers:
            if w.pid is not None:
                w.join(2)
                if w.is_alive():
                    w.terminate()
                    w.join()
    out.write("#END " + json.dumps(dict(throttled_final=read_throttled(), temperature_final_c=read_temperature_c(),
                                        finished_unix=time.time())) + "\n")
    out.flush()


if __name__ == "__main__":
    main()
