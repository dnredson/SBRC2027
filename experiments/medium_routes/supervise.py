"""Safety supervisor for campaign.py (medium-demand fixed routes).  Registered before the smoke and the collection.

campaign.py continues after an exception and the e06b load generator has no parent-loss guard (its burners stop
only at their own deadline, warmup + duration + cooldown <= 380 s).  This wrapper runs campaign.py in its own
process group and stops everything on the first of:

  - the calibration safety criteria (configs/testbed/matrix.service-calibration.json "safety", reused unchanged):
    throttled != 0x0, Pi temperature > 75 C, new kernel I/O / ext4 / under-voltage errors versus the baseline,
    no status from a remote device for > 60 s (loss of control);
  - target worker silent for > 30 s during a run's measured window (lightweight `info` ping every 10 s, only to the
    route's node and only inside [t0 + warmup, t0 + warmup + duration]);
  - any runner exception (a new line in failures.jsonl), so nothing continues after an error.

On a trip: SIGINT then SIGKILL to the campaign process group, every loadgen stopped on every node, leftover testbed
components stopped, SAFETY_STOP.json written.  No automatic re-execution, no reboot, nothing touches storage.
Exit codes: campaign's own code when no trip; 3 on a trip.
"""
import argparse
import json
import os
import signal
import subprocess
import sys
import threading
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "experiments", "service_calibration"))
import run_calibration as RC  # noqa: E402  (Monitor, kill_load, SSH; reused unchanged)
from freshbind.testbed.common import send_request  # noqa: E402

STALE = "freshbind/testbed/(agent|truth|loadgen|worker|controller|reqgen|truth_server).py"
PING_EVERY_S = 10


def stop_testbed(inv):
    for n in inv["nodes"]:
        if n.get("ssh"):
            subprocess.call(RC.SSH + [n["ssh"], "pkill -INT -f '%s'; sleep 2; pkill -KILL -f '%s'; true" % (STALE, STALE)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
    subprocess.call(["bash", "-c", "pkill -INT -f '%s'; sleep 2; pkill -KILL -f '%s'; true" % (STALE, STALE)])


def current_window(out):
    """(run_id, fixed node, t_start, t_end) of the run currently being measured, from its plan.json."""
    try:
        order = json.load(open(os.path.join(out, "order.json")))
    except (OSError, ValueError):
        return None
    for rid in order:
        d = os.path.join(out, rid)
        if os.path.exists(os.path.join(d, "DONE")) or not os.path.exists(os.path.join(d, "plan.json")):
            continue
        try:
            run = json.load(open(os.path.join(d, "run.json")))["run"]
            t0 = json.load(open(os.path.join(d, "plan.json")))["t0"]
        except (OSError, ValueError, KeyError):
            return None
        if t0 is None:
            return None
        start = t0 + run.get("warmup_s", 30)
        return rid, run["fixed_node"], start, start + run["duration_s"]
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--inventory", required=True)
    ap.add_argument("--matrix", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--safety-from", default=os.path.join(ROOT, "configs/testbed/matrix.service-calibration.json"))
    a = ap.parse_args()
    inv = json.load(open(a.inventory))
    safety = dict(json.load(open(a.safety_from))["safety"])
    os.makedirs(a.out, exist_ok=True)
    nodes = {n["name"]: n for n in inv["nodes"]}

    state = dict(proc=None, tripped=None)
    handled = threading.Event()

    def write_stop(reason, **extra):
        with open(os.path.join(a.out, "SAFETY_STOP.json"), "w") as f:
            json.dump(dict(t=state["t_trip"], reason=reason, window=current_window(a.out), **extra), f, indent=1)

    def on_trip(reason):
        state["tripped"], state["t_trip"] = reason, time.time()
        write_stop(reason, cleanup="in progress")       # recorded first, before any cleanup
        p = state["proc"]
        if p and p.poll() is None:
            try:
                os.killpg(p.pid, signal.SIGINT)
            except ProcessLookupError:
                pass
        RC.kill_load(inv)
        if p:
            try:
                p.wait(timeout=20)
            except subprocess.TimeoutExpired:
                os.killpg(p.pid, signal.SIGKILL)
        stop_testbed(inv)
        write_stop(reason, cleanup="done", t_cleanup_done=time.time())
        handled.set()

    mon = RC.Monitor(inv, dict(safety=safety), a.out, on_trip)
    mon.start()
    if not mon.wait_first_status(90):
        mon.write("no initial status from every remote device; not starting")
        mon.stop()
        sys.exit(4)
    mon.write("baseline %s" % json.dumps(mon.baseline, sort_keys=True))

    cmd = [sys.executable, os.path.join(ROOT, "freshbind/testbed/campaign.py"), "--inventory", a.inventory,
           "--matrix", a.matrix, "--out", a.out]
    log = open(os.path.join(a.out, "campaign.stdout.log"), "a")
    state["proc"] = subprocess.Popen(cmd, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    mon.write("campaign started pid %d: %s" % (state["proc"].pid, " ".join(cmd)))

    def watch():
        fail_path = os.path.join(a.out, "failures.jsonl")
        ok_at = {}
        while state["proc"].poll() is None and not state["tripped"]:
            if os.path.exists(fail_path) and os.path.getsize(fail_path) > 0:
                mon.trip("runner exception: %s" % open(fail_path).read().strip()[-500:])
                return
            w = current_window(a.out)
            now = time.time()
            if w and w[2] <= now <= w[3]:
                rid, node = w[0], nodes[w[1]]
                ok_at.setdefault(rid, w[2])
                try:
                    send_request(node["host"], int(node["port"]), dict(task="info"), timeout=5)
                    ok_at[rid] = time.time()
                except Exception as exc:
                    if time.time() - ok_at[rid] > safety["worker_silence_s"]:
                        mon.trip("%s: worker silent for > %ds in %s (%r)" % (w[1], safety["worker_silence_s"], rid, exc))
                        return
            time.sleep(PING_EVERY_S)

    th = threading.Thread(target=watch, daemon=True)
    th.start()
    rc = state["proc"].wait()
    time.sleep(1)
    mon.write("campaign exit %s" % rc)
    if not state["tripped"] and os.path.exists(os.path.join(a.out, "failures.jsonl")):
        mon.trip("runner exception recorded at exit")
    if state["tripped"]:
        # the stop path runs in a monitor thread: wait for its cleanup before exiting (daemon threads die with us)
        mon.write("waiting for trip cleanup: %s" % handled.wait(180))
    mon.stop()
    sys.exit(3 if state["tripped"] else rc)


if __name__ == "__main__":
    main()
