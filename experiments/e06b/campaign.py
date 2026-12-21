"""E0.6b campaign orchestrator (PROPOSAL; do not run before the researcher approves PROPOSAL.md).

Same mechanics as experiments/e05/campaign.py (per-device sequential queues, seeded order,
checkpoint = CSV + SHA-256 sidecar, failures.jsonl, never overwriting) with the E0.6b matrix:
3 devices x 4 levels x 2 amplitudes x 5 dynamics, seed 301, device-specific schedules.
"""
import argparse
import itertools
import json
import os
import random
import shutil
import subprocess
import sys
import threading
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "experiments", "e05"))
from campaign import DEVICES, sha256, valid  # noqa: E402  (E0.5 orchestrator helpers)
from freshbind.testbed.e06b_profiles import AMPLITUDES_PP, DYNAMICS, LEVELS  # noqa: E402

SEED = 301


def run_id(device, dyn, level, amp, seconds):
    return "%s-%s-%02d-a%02d-%d-%ds" % (device, dyn, round(level * 100), round(amp), SEED, seconds)


def command(device, dyn, level, amp, seconds, warmup):
    ssh, repo, py, cpus, taskset = DEVICES[device]
    args = [py, "freshbind/testbed/e05_collect.py", "--generator", "e06b", "--profile", dyn, "--mean", str(level),
            "--amp", str(amp), "--device", device, "--seed", str(SEED), "--seconds", str(seconds),
            "--warmup", str(warmup)] + (["--cpus", cpus] if cpus else [])
    if ssh:
        return ["ssh", "-o", "BatchMode=yes", "-o", "LogLevel=ERROR", "-o", "ServerAliveInterval=15", ssh,
                "cd %s && exec %s" % (repo, " ".join(args))]
    return ["taskset", "-c", taskset] + args


def loop(device, runs, out, seconds, warmup, lock):
    for dyn, level, amp in runs:
        rid = run_id(device, dyn, level, amp, seconds)
        path = os.path.join(out, "raw", device, rid + ".csv")
        if valid(path, seconds):
            continue
        for p in (path, path + ".sha256"):
            if os.path.exists(p):
                dest = os.path.join(out, "_incomplete", "%s.%d" % (os.path.basename(p), int(time.time())))
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                shutil.move(p, dest)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".part"
        with open(tmp, "w") as f, open(tmp + ".err", "w") as err:
            code = subprocess.call(command(device, dyn, level, amp, seconds, warmup), stdout=f, stderr=err,
                                   cwd=ROOT if DEVICES[device][0] is None else None)
        ok = False
        if code == 0:
            os.replace(tmp, path)
            with open(path + ".sha256", "w") as f:
                f.write("%s  %s\n" % (sha256(path), os.path.basename(path)))
            ok = valid(path, seconds)
        if not ok:
            with lock, open(os.path.join(out, "failures.jsonl"), "a") as f:
                f.write(json.dumps(dict(run=rid, exit=code, t=time.time())) + "\n")
        print("[%s] %s %s" % (device, rid, "OK" if ok else "FAILED"), flush=True)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--out", required=True)
    p.add_argument("--devices", nargs="*", default=list(DEVICES))
    p.add_argument("--seconds", type=int, default=300)
    p.add_argument("--warmup", type=int, default=60)
    p.add_argument("--smoke", action="store_true", help="level 0.45, amplitude 18, every dynamics (60 s)")
    p.add_argument("--i-have-approval", action="store_true", help="required for the full confirmatory campaign")
    a = p.parse_args()
    if not a.smoke and not a.i_have_approval:
        sys.exit("E0.6b full campaign requires researcher approval of experiments/e06b/PROPOSAL.md")
    plan = {}
    for dev in a.devices:
        runs = ([(d, 0.45, 18.0) for d in DYNAMICS] if a.smoke else
                list(itertools.product(DYNAMICS, LEVELS, AMPLITUDES_PP)))
        random.Random("2706-%s" % dev).shuffle(runs)
        plan[dev] = runs
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "order.json"), "w") as f:
        json.dump({d: [run_id(d, *r, a.seconds) for r in runs] for d, runs in plan.items()}, f, indent=1)
    lock = threading.Lock()
    th = [threading.Thread(target=loop, args=(d, plan[d], a.out, a.seconds, a.warmup, lock)) for d in a.devices]
    for t in th:
        t.start()
    for t in th:
        t.join()


if __name__ == "__main__":
    main()
