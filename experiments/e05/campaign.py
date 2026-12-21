"""E0.5 campaign orchestrator (desktop).

One worker thread per device; within a device runs are strictly sequential, in a
seeded random order (order is saved).  Devices are distinct physical machines,
so they run concurrently.  On LuffyUB the collector is confined to cores 4-7,
leaving 0-3 to the orchestrator and OS.

Checkpoint: <out>/raw/<device>/<run_id>.csv is valid iff it has the #META and
#END lines and the expected number of samples and its .sha256 sidecar matches.
Valid runs are skipped on resume; invalid/partial files are moved to
<out>/_incomplete/ (never deleted or overwritten).  Failures go to failures.jsonl.
"""
import argparse
import hashlib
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
from freshbind.testbed.e05_profiles import MEANS, PROFILES  # noqa: E402



def _ssh_target(device, env, inv_prefix):
    """SSH target from the environment or from the local, git-ignored configs/testbed/inventory.json.
    Unresolved targets become a non-resolvable marker so that ssh fails loudly (never falls back to local)."""
    if os.environ.get(env):
        return os.environ[env]
    try:
        with open(os.path.join(ROOT, "configs", "testbed", "inventory.json")) as f:
            for n in json.load(f)["nodes"]:
                if n["name"].startswith(inv_prefix) and n.get("ssh"):
                    return n["ssh"]
    except (OSError, ValueError, KeyError):
        pass
    return "UNCONFIGURED-%s-set-%s" % (device, env)


DEVICES = {
    # name: (ssh target or None, remote repo, python, cpus, local taskset)
    "ros": (_ssh_target("ros", "FRESHBIND_SSH_ROS", "mist"), "~/freshbind-tb", "python3", "", None),
    "jetson": (_ssh_target("jetson", "FRESHBIND_SSH_JETSON", "fog"), "~/freshbind-tb", "python3", "", None),
    "luffyub": (None, ROOT, sys.executable, "4-7", "4-7"),
}
SEEDS = (201, 202, 203)


def run_id(device, profile, mean, seed, seconds):
    return "%s-%s-%02d-%d-%ds" % (device, profile, int(round(mean * 100)), seed, seconds)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def valid(path, seconds):
    side = path + ".sha256"
    if not (os.path.exists(path) and os.path.exists(side)):
        return False
    if open(side).read().split()[0] != sha256(path):
        return False
    lines = open(path).read().splitlines()
    return (lines[0].startswith("#META") and lines[-1].startswith("#END")
            and len(lines) == seconds * 4 + 3)


def command(device, profile, mean, seed, seconds, warmup):
    ssh, repo, py, cpus, taskset = DEVICES[device]
    args = [py, "freshbind/testbed/e05_collect.py", "--profile", profile, "--mean", str(mean), "--seed", str(seed),
            "--seconds", str(seconds), "--warmup", str(warmup)] + (["--cpus", cpus] if cpus else [])
    if ssh:
        return ["ssh", "-o", "BatchMode=yes", "-o", "LogLevel=ERROR", "-o", "ServerAliveInterval=15", ssh,
                "cd %s && exec %s" % (repo, " ".join(args))]
    return ["taskset", "-c", taskset] + args


def device_loop(device, runs, out, seconds, warmup, lock):
    for profile, mean, seed in runs:
        rid = run_id(device, profile, mean, seed, seconds)
        path = os.path.join(out, "raw", device, rid + ".csv")
        if valid(path, seconds):
            print("[%s] %s valid, skipped" % (device, rid), flush=True)
            continue
        for p in (path, path + ".sha256"):
            if os.path.exists(p):
                dest = os.path.join(out, "_incomplete", "%s.%d.%s" % (os.path.basename(p), int(time.time()), device))
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                shutil.move(p, dest)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".part"
        t0 = time.time()
        with open(tmp, "w") as f, open(tmp + ".err", "w") as err:
            code = subprocess.call(command(device, profile, mean, seed, seconds, warmup), stdout=f, stderr=err,
                                   cwd=ROOT if DEVICES[device][0] is None else None)
        ok = False
        if code == 0:
            os.replace(tmp, path)
            with open(path + ".sha256", "w") as f:
                f.write("%s  %s\n" % (sha256(path), os.path.basename(path)))
            ok = valid(path, seconds)
            os.remove(tmp + ".err") if os.path.getsize(tmp + ".err") == 0 else None
        if not ok:
            with lock, open(os.path.join(out, "failures.jsonl"), "a") as f:
                f.write(json.dumps(dict(run=rid, exit=code, t=time.time(),
                                        stderr=open(tmp + ".err").read()[-2000:] if os.path.exists(tmp + ".err")
                                        else "")) + "\n")
        print("[%s] %s %s in %.0fs" % (device, rid, "OK" if ok else "FAILED", time.time() - t0), flush=True)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--out", required=True)
    p.add_argument("--devices", nargs="*", default=list(DEVICES))
    p.add_argument("--seconds", type=int, default=300)
    p.add_argument("--warmup", type=int, default=60)
    p.add_argument("--order-seed", type=int, default=2705)
    p.add_argument("--smoke", action="store_true", help="1 seed (201), all profiles x means")
    p.add_argument("--only", nargs="*", default=None,
                   help="protocol re-runs: run ids to repeat (write to a separate --out)")
    a = p.parse_args()
    seeds = (201,) if a.smoke else SEEDS
    os.makedirs(a.out, exist_ok=True)
    plan = {}
    for dev in a.devices:
        runs = list(itertools.product(PROFILES, MEANS, seeds))
        random.Random("%d-%s" % (a.order_seed, dev)).shuffle(runs)
        if a.only is not None:
            runs = [r for r in runs if run_id(dev, *r, a.seconds) in a.only]
        plan[dev] = runs
    order_path = os.path.join(a.out, "order.json")
    record = {d: [run_id(d, *r, a.seconds) for r in runs] for d, runs in plan.items()}
    if os.path.exists(order_path):
        saved = json.load(open(order_path))
        assert all(saved.get(d) == v for d, v in record.items()), "order changed: use a new --out"
    else:
        json.dump(dict(record, seconds=a.seconds, warmup=a.warmup, order_seed=a.order_seed), open(order_path, "w"),
                  indent=1)
    lock = threading.Lock()
    threads = [threading.Thread(target=device_loop, args=(d, plan[d], a.out, a.seconds, a.warmup, lock))
               for d in a.devices]
    for t in threads:
        t.start()
    for t in threads:
        t.join()


if __name__ == "__main__":
    main()
