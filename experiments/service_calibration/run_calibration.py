"""Physical service-model calibration runner (registered in experiments/service_calibration/PROTOCOL.md).

Design: sessions x devices x (level x mechanism) steps.  A *unit* is one (session, device): the full request
path (reqgen -> controller -> worker, emulated WAN RTT for the cloud) is started once, with every node's worker,
agent and truth sender running (only the target device receives requests and load), then the 12 steps of the
unit run back to back in a seeded random order.  Per step: the worker affinity is set (M1 = the worker's
original affinity; M2 = worker and every pool child pinned to one loaded core, verified through
/proc/<pid>/status), a stationary load (`loadgen.py --generator step`) starts on the target device at t_s, and
the reqgen sends 1 req/s from t_s + settle for `measure` seconds.  100 % load lasts at most 60 s *including*
the settle period (15 s settle + 45 s measure).

Checkpointing: a unit is complete iff DONE exists and MANIFEST.sha256 verifies; complete units are skipped
on resume.  An incomplete unit directory is moved to _incomplete/ (never deleted) and the unit is retried
once (infrastructure failures).  Safety stops are never retried: the campaign halts, data are preserved and
SAFETY_STOP.json records the reason.

Safety (any of these stops the campaign immediately; load generators are killed first):
  Pi throttled != 0x0; Pi temperature > 75 C; new kernel I/O / ext4 / under-voltage messages, or a higher
  ext4 errors_count, relative to the campaign baseline (Pi and Jetson); loss of control of a device (its
  status stream silent for > ssh_silence_s); target worker silent (no `info` reply) for > 30 s, or a request
  that timed out (controller task timeout = 30 s).
Load generators are bounded by construction: each burner stops at its own wall-clock deadline and as soon as
the loadgen process disappears (e.g. lost SSH session), and the whole command runs under `timeout`.

Usage: run_calibration.py --matrix configs/testbed/matrix.service-calibration.json \
          --inventory configs/testbed/inventory.refresh-pilot.json --out results/service-calibration/campaign
"""
import argparse
import json
import math
import os
import random
import re
import signal
import subprocess
import sys
import threading
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, ROOT)
from freshbind.testbed import campaign as C  # noqa: E402
from freshbind.testbed.common import send_request  # noqa: E402

TB = C.TB
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "-o", "LogLevel=ERROR",
       "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=3"]
STATUS_LOOP = r"""
kcount() { (journalctl -k -b 0 --no-pager 2>/dev/null; dmesg 2>/dev/null) | grep -ciE 'i/o error|mmc.*(error|timeout)|ext4-fs error|under-voltage|undervoltage'; }
K=$(kcount); I=0
while true; do
  T=$(awk '{print $1/1000}' /sys/class/thermal/thermal_zone0/temp 2>/dev/null)
  TH=$(vcgencmd get_throttled 2>/dev/null | cut -d= -f2)
  E4=$(cat /sys/fs/ext4/mmcblk0p*/errors_count 2>/dev/null | awk '{s+=$1} END{if (NR) print s}')
  I=$((I+1)); if [ $((I % %KEVERY%)) -eq 0 ]; then K=$(kcount); fi
  echo "STATUS ts=$(date +%s.%N) temp=${T:-na} throttled=${TH:-na} ext4=${E4:-na} kern=${K:-na}"
  sleep %EVERY%
done
"""

class SafetyStop(Exception):
    pass


def step_list(matrix, session, device):
    steps = [(lvl, mech) for lvl in matrix["levels"] for mech in matrix["mechanisms"]]
    rnd = random.Random("calib-%s-%s-%s" % (session["name"], session["seed"], device))
    rnd.shuffle(steps)
    return steps


def device_order(matrix, session):
    devs = list(matrix["devices"])
    random.Random("calib-devices-%s-%s" % (session["name"], session["seed"])).shuffle(devs)
    return devs


def step_timing(matrix, level):
    if level >= matrix["full_load_level"]:
        settle, measure = matrix["full_load_settle_s"], matrix["full_load_measure_s"]
        assert settle + measure <= matrix["max_full_load_s"], "full-load step exceeds the safety limit"
        return settle, measure, matrix["gap_after_full_s"]
    return matrix["settle_s"], matrix["measure_s"], matrix["gap_s"]


def plan_summary(matrix):
    """Every configuration exactly once per session; used by tests and written to the campaign directory."""
    out = []
    for s in matrix["sessions"]:
        for d in device_order(matrix, s):
            for k, (lvl, mech) in enumerate(step_list(matrix, s, d)):
                settle, measure, gap = step_timing(matrix, lvl)
                out.append(dict(session=s["name"], device=d, step=k, level=lvl, mechanism=mech, settle_s=settle,
                                measure_s=measure, gap_s=gap, load_s=settle + measure))
    return out


class Monitor(object):
    """Bench safety monitor.  One long-lived SSH status stream per remote device (low overhead, and its silence
    is itself the loss-of-control signal) plus `info` pings to the target worker."""

    def __init__(self, inv, matrix, outdir, on_trip):
        self.inv, self.cfg, self.on_trip = inv, matrix["safety"], on_trip
        self.log = open(os.path.join(outdir, "safety_monitor.log"), "a")
        self.lock = threading.Lock()
        self.reason = None
        self.last = {}
        self.baseline = {}
        self.target = None
        self.worker_ok = time.time()
        self.halt = False
        self.streams = []

    def write(self, msg):
        with self.lock:
            self.log.write("%.3f %s\n" % (time.time(), msg))
            self.log.flush()

    def trip(self, reason):
        with self.lock:
            if self.reason:
                return
            self.reason = reason
        self.write("TRIP %s" % reason)
        try:
            self.on_trip(reason)
        except Exception as exc:  # never let the stop path die silently
            self.write("on_trip error %r" % (exc,))

    def _stream(self, node):
        every = int(self.cfg["monitor_every_s"])
        kevery = max(1, int(self.cfg["kernel_check_every_s"]) // every)
        script = STATUS_LOOP.replace("%EVERY%", str(every)).replace("%KEVERY%", str(kevery))
        while not self.halt:
            p = subprocess.Popen(SSH + [node["ssh"], "bash -s"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, universal_newlines=True, start_new_session=True)
            self.streams.append(p)
            p.stdin.write(script)
            p.stdin.close()
            for line in p.stdout:
                if self.halt:
                    break
                if line.startswith("STATUS"):
                    self._check(node["name"], line.strip())
                else:
                    self.write("%s: %s" % (node["name"], line.strip()))
            if not self.halt:
                self.write("%s: status stream ended (rc=%s), reconnecting" % (node["name"], p.poll()))
                time.sleep(5)

    def _check(self, name, line):
        kv = dict(x.split("=", 1) for x in line.split()[1:])
        now = time.time()
        self.last[name] = now
        self.write("%s %s" % (name, line))
        base = self.baseline.setdefault(name, {})
        for k in ("kern", "ext4"):
            v = kv.get(k, "na")
            if v not in ("na", ""):
                v = int(float(v))
                if k not in base:
                    base[k] = v
                elif v > base[k]:
                    self.trip("%s: new kernel/ext4 errors (%s %d -> %d)" % (name, k, base[k], v))
        th = kv.get("throttled", "na")
        if th not in ("na", "") and int(th, 16) != 0:
            self.trip("%s: throttled=%s" % (name, th))
        t = kv.get("temp", "na")
        if name == "mist-ros" and t not in ("na", "") and float(t) > self.cfg["pi_temp_max_c"]:
            self.trip("%s: temperature %.1f C > %.1f" % (name, float(t), self.cfg["pi_temp_max_c"]))

    def _watch(self):
        while not self.halt:
            now = time.time()
            for n in self.inv["nodes"]:
                if n.get("ssh"):
                    seen = self.last.get(n["name"], self.started)
                    if now - seen > self.cfg["ssh_silence_s"]:
                        self.trip("%s: no status for %.0f s (loss of control)" % (n["name"], now - seen))
            tgt = self.target
            if tgt is not None:
                try:
                    send_request(tgt["host"], int(tgt["port"]), dict(task="info"), timeout=5)
                    self.worker_ok = time.time()
                except Exception as exc:
                    if time.time() - self.worker_ok > self.cfg["worker_silence_s"]:
                        self.trip("%s: worker silent for > %ds (%r)" % (tgt["name"], self.cfg["worker_silence_s"], exc))
            time.sleep(5)

    def start(self):
        self.started = time.time()
        for n in self.inv["nodes"]:
            if n.get("ssh"):
                threading.Thread(target=self._stream, args=(n,), daemon=True).start()
        threading.Thread(target=self._watch, daemon=True).start()

    def wait_first_status(self, timeout=60):
        deadline = time.time() + timeout
        remote = [n["name"] for n in self.inv["nodes"] if n.get("ssh")]
        while time.time() < deadline:
            if all(r in self.last for r in remote):
                return True
            time.sleep(1)
        return False

    def stop(self):
        self.halt = True
        for p in self.streams:
            try:
                os.killpg(p.pid, signal.SIGTERM)
            except (ProcessLookupError, PermissionError):
                pass


def kill_load(inv):
    """Stop every load generator on every device (remote first, then local)."""
    for n in inv["nodes"]:
        if n.get("ssh"):
            subprocess.call(SSH + [n["ssh"], "pkill -INT -f 'freshbind/testbed/loadgen.py' ; sleep 1; "
                                              "pkill -KILL -f 'freshbind/testbed/loadgen.py'; true"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
    subprocess.call(["bash", "-c", "pkill -INT -f 'freshbind/testbed/loadgen.py'; sleep 1; "
                                   "pkill -KILL -f 'freshbind/testbed/loadgen.py'; true"])


def write_nodes(inv, path):
    with open(path, "w") as f:
        json.dump([dict(name=n["name"], host=n["host"], port=n["port"], speed=n.get("speed", 1.0),
                        slots=n.get("slots") or n.get("ncpu", 1), rtt_ms=n.get("rtt_ms", 0.0),
                        us_per_point=n.get("us_per_point"), emulated_rtt_ms=n.get("emulated_rtt_ms", 0.0),
                        probe=bool(n.get("probe")), probe_port=n.get("probe_port")) for n in inv["nodes"]],
                  f, indent=1)


def set_affinity(node, cores):
    r = send_request(node["host"], int(node["port"]), dict(task="affinity", params=dict(cores=cores)), timeout=10)
    if not r or not r.get("ok"):
        raise RuntimeError("affinity call failed: %r" % (r,))
    return r


def parse_list(text):
    out = set()
    for part in (text or "").split(","):
        if part:
            lo, _, hi = part.partition("-")
            out.update(range(int(lo), int(hi or lo) + 1))
    return out


def run_unit(matrix, inv, session, device, unit_dir, monitor, state):
    ports = inv.get("ports", {})
    ctl = inv["controller_host"]
    tport, oport, rport, truth_port = (ports.get("telemetry", 7200), ports.get("oracle", 7201),
                                       ports.get("request", 7000), ports.get("truth", 7300))
    steps = step_list(matrix, session, device)
    span = matrix["unit_warmup_s"] + sum(sum(step_timing(matrix, l)) + 20 for l, _ in steps) + 120
    nodes_file = os.path.join(unit_dir, "nodes.json")
    write_nodes(inv, nodes_file)
    target = [n for n in inv["nodes"] if n["name"] == device][0]
    tidx = [n["name"] for n in inv["nodes"]].index(device)
    py = os.path.expanduser(inv.get("python", sys.executable))
    plan = [("truth-server", [py, os.path.join(TB, "truth.py"), "serve", "--port", truth_port,
                              "--outdir", os.path.join(unit_dir, "truth"), "--forward", "127.0.0.1:%d" % oport], None),
            ("controller", [py, os.path.join(TB, "controller.py"), "--nodes", nodes_file, "--policy", "fixed",
                            "--fixed-node", device, "--outdir", unit_dir, "--telemetry-port", tport,
                            "--oracle-port", oport, "--request-port", rport, "--inflight-weight", 1.0,
                            "--seed", session["seed"], "--duration", span,
                            "--task-timeout", matrix["task_timeout_s"]], None)]
    for i, n in enumerate(inv["nodes"]):
        tag = "%s-%s" % (session["name"], device)
        plan.append(("worker-" + n["name"], C.node_cmd(n, inv, "worker.py", [
            "--node", n["name"], "--port", n["port"], "--tag", tag, "--slots", n.get("slots", 0) or n.get("ncpu", 1)],
            span), n))
        plan.append(("truth-" + n["name"], C.node_cmd(n, inv, "truth.py", [
            "send", "--node", n["name"], "--server", "%s:%d" % (ctl, truth_port), "--hz", matrix["truth_hz"],
            "--per-core", "--duration", span - 10], span), n))
        plan.append(("agent-" + n["name"], C.node_cmd(n, inv, "agent.py", [
            "--node", n["name"], "--controller", "%s:%d" % (ctl, tport), "--interval", matrix["interval_s"],
            "--phase", (i + 0.5) / len(inv["nodes"]), "--loss", 0.0,
            "--extra-delay-ms", float(n.get("telemetry_delay_ms", 0.0)), "--seed", session["seed"],
            "--duration", span - 10]
            # probe endpoint only so that clock_monitor.py can measure node-controller offsets (D4); the
            # controller never probes in this campaign (no --refresh)
            + (["--probe-port", n["probe_port"], "--probe-delay-ms", 0.0] if n.get("probe") and n.get("probe_port") else []),
            span), n))
    with open(os.path.join(unit_dir, "plan.json"), "w") as f:
        json.dump(dict(session=session, device=device, steps=steps,
                       plan=[(name, [str(c) for c in cmd]) for name, cmd, _ in plan]), f, indent=1)
    os.makedirs(os.path.join(unit_dir, "logs"), exist_ok=True)
    C.cleanup_stale(inv, os.path.join(unit_dir, "logs", "preflight.log"))
    procs = []
    steps_log = open(os.path.join(unit_dir, "steps.jsonl"), "a")
    try:
        for name, cmd, node in plan:
            procs.append((name, C.Proc([str(c) for c in cmd], os.path.join(unit_dir, "logs", name + ".log"), node)))
            time.sleep(0.3)
        tag = "%s-%s" % (session["name"], device)
        C.verify_workers(inv, tag)
        monitor.target, monitor.worker_ok = target, time.time()
        info = send_request(target["host"], int(target["port"]), dict(task="info"), timeout=10)
        base = None
        for pid, allowed in (info.get("affinity") or {}).items():
            base = parse_list(allowed)
            break
        time.sleep(matrix["unit_warmup_s"])
        for k, (level, mech) in enumerate(steps):
            if monitor.reason:
                raise SafetyStop(monitor.reason)
            settle, measure, gap = step_timing(matrix, level)
            want = None if mech == "M1" else [matrix["m2_core"][device]]
            aff = set_affinity(target, want)
            # M1 restores the worker's own start-up affinity (os.sched_getaffinity, i.e. the ONLINE cpus it may use;
            # /proc lists offline cpus too, e.g. Jetson 5 W mode with 2 of 4 cores online), M2 pins to one core.
            expect = set(aff["requested"]) if want is None else set(want)
            slots = target.get("slots", 0) or target.get("ncpu", 1)
            aff_ok = (all(parse_list(v) == expect for v in aff["pids"].values()) and aff["n_children"] == slots)
            if not aff_ok:
                raise RuntimeError("affinity verification failed: %r (expected %s)" % (aff, sorted(expect)))
            t_s = math.ceil(time.time() + 4)
            lg_seed = session["seed"] * 1000 + tidx * 100 + k
            lg = C.node_cmd(target, inv, "loadgen.py", [
                "--generator", "step", "--profile", "stable", "--intensity", level, "--seed", lg_seed,
                "--duration", settle + measure, "--start-at", "%.3f" % t_s,
                "--max-full-load-s", matrix["max_full_load_s"]]
                + (["--cpus", target["cores"]] if target.get("cores") and not target.get("ssh") else []),
                settle + measure + 40)
            lp = C.Proc([str(c) for c in lg], os.path.join(unit_dir, "logs", "loadgen-step%02d.log" % k), target)
            state["load"] = lp
            req_log = os.path.join(unit_dir, "requests-step%02d.jsonl" % k)
            rq_cmd = [py, os.path.join(TB, "reqgen.py"), "--controller", "127.0.0.1:%d" % rport,
                      "--rate", matrix["rate"], "--duration", measure, "--demand", matrix["demand"],
                      "--seed", lg_seed, "--arrivals", matrix["arrivals"], "--log", req_log,
                      "--start-at", "%.3f" % (t_s + settle)]
            rec = dict(step=k, level=level, mechanism=mech, t_s=t_s, settle_s=settle, measure_s=measure,
                       measure_start=t_s + settle, measure_end=t_s + settle + measure, load_seed=lg_seed,
                       affinity=aff, affinity_ok=aff_ok, affinity_at_unit_start=sorted(base) if base else None, loadgen_cmd=[str(c) for c in lg],
                       reqgen_cmd=[str(c) for c in rq_cmd], t_announce=time.time())
            rq = C.Proc([str(c) for c in rq_cmd], os.path.join(unit_dir, "logs", "reqgen-step%02d.log" % k))
            state["reqgen"] = rq
            code = rq.wait(settle + measure + 120)
            lcode = lp.wait(settle + measure + 60)
            state["load"] = state["reqgen"] = None
            rec.update(reqgen_rc=code, loadgen_rc=lcode, t_end=time.time())
            n_ok = n_fail = n_timeout = 0
            if os.path.exists(req_log):
                for line in open(req_log):
                    r = json.loads(line)
                    if r.get("ok"):
                        n_ok += 1
                    else:
                        n_fail += 1
                        if (r.get("e2e_mono_ms") or 0) >= 1000.0 * matrix["task_timeout_s"]:
                            n_timeout += 1
            rec.update(n_ok=n_ok, n_fail=n_fail, n_timeout=n_timeout)
            steps_log.write(json.dumps(rec) + "\n")
            steps_log.flush()
            print("    step %02d level=%s %s ok=%d fail=%d timeout=%d" % (k, level, mech, n_ok, n_fail, n_timeout),
                  flush=True)
            if monitor.reason:
                raise SafetyStop(monitor.reason)
            if n_timeout:
                monitor.trip("%s: %d request(s) timed out (worker unresponsive >= %ss)"
                             % (device, n_timeout, matrix["task_timeout_s"]))
                raise SafetyStop(monitor.reason)
            if code != 0:
                raise RuntimeError("reqgen exit %s at step %d" % (code, k))
            time.sleep(gap)
        set_affinity(target, None)
    finally:
        monitor.target = None
        steps_log.close()
        kill_load(inv)
        for n in inv["nodes"]:
            if n.get("ssh"):
                subprocess.call(SSH + [n["ssh"], "pkill -INT -f 'freshbind/testbed/(agent|truth|loadgen|worker).py' || true"],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
        for name, p in reversed(procs):
            if not (p.cmd and p.cmd[0] == "ssh"):
                p.stop(signal.SIGINT)
        for name, p in procs:
            p.wait(20)


def remote_temps(inv):
    out = {}
    for n in inv["nodes"]:
        if n.get("ssh"):
            try:
                txt = subprocess.check_output(SSH + [n["ssh"], "cat /sys/class/thermal/thermal_zone*/temp"],
                                              universal_newlines=True, timeout=20)
                out[n["name"]] = max(int(x) / 1000.0 for x in txt.split())
            except Exception as exc:
                out[n["name"]] = None
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--matrix", required=True)
    ap.add_argument("--inventory", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--preflight", default="", help="shell command run before each session (output saved)")
    ap.add_argument("--sessions", default="", help="comma list of session names to run (smoke); default all")
    ap.add_argument("--no-session-gap", action="store_true", help="smoke only")
    a = ap.parse_args()
    matrix = json.load(open(a.matrix))
    inv = json.load(open(a.inventory))
    os.makedirs(a.out, exist_ok=True)
    plan = plan_summary(matrix)
    ppath = os.path.join(a.out, "plan.json")
    if os.path.exists(ppath):
        assert json.load(open(ppath)) == plan, "matrix changed: use a new --out directory"
    else:
        json.dump(plan, open(ppath, "w"), indent=1)
        json.dump(matrix, open(os.path.join(a.out, "matrix.json"), "w"), indent=1)
    state = dict(load=None, reqgen=None)

    def on_trip(reason):
        kill_load(inv)
        for k in ("reqgen", "load"):
            if state.get(k):
                state[k].stop(signal.SIGKILL)
        with open(os.path.join(a.out, "SAFETY_STOP.json"), "w") as f:
            json.dump(dict(t=time.time(), reason=reason), f, indent=1)

    monitor = Monitor(inv, matrix, a.out, on_trip)
    monitor.start()
    if not monitor.wait_first_status(90):
        monitor.trip("no status stream from remote devices at start")
    sessions_log = os.path.join(a.out, "sessions.jsonl")
    baseline_temps = None
    if os.path.exists(os.path.join(a.out, "baseline_temps.json")):
        baseline_temps = json.load(open(os.path.join(a.out, "baseline_temps.json")))
    last_end = None
    if os.path.exists(sessions_log):
        ends = [json.loads(l).get("end") for l in open(sessions_log) if l.strip()]
        ends = [e for e in ends if e]
        last_end = max(ends) if ends else None
    wanted = set(a.sessions.split(",")) if a.sessions else None
    rc = 0
    try:
        for s in matrix["sessions"]:
            if wanted and s["name"] not in wanted:
                continue
            devs = device_order(matrix, s)
            todo = [d for d in devs if not C.verify(os.path.join(a.out, s["name"], d))]
            if not todo:
                print("session %s complete, skipped" % s["name"], flush=True)
                continue
            srec = dict(session=s["name"], seed=s["seed"], devices=devs, planned_start=time.time())
            if last_end and not a.no_session_gap:
                wait = matrix["session_gap_s"] - (time.time() - last_end)
                if wait > 0:
                    print("session gap: waiting %.0f s" % wait, flush=True)
                    t_end = time.time() + wait
                    while time.time() < t_end:
                        if monitor.reason:
                            raise SafetyStop(monitor.reason)
                        time.sleep(min(10, max(0.0, t_end - time.time())))
            temps = remote_temps(inv)
            if baseline_temps is None:
                baseline_temps = temps
                json.dump(temps, open(os.path.join(a.out, "baseline_temps.json"), "w"), indent=1)
            tr = matrix["thermal_recovery"]
            waited = 0
            while any(temps.get(k) is not None and v is not None and temps[k] > v + tr["max_rise_over_baseline_c"]
                      for k, v in baseline_temps.items()) and waited < tr["max_extra_wait_s"]:
                time.sleep(tr["check_every_s"])
                waited += tr["check_every_s"]
                temps = remote_temps(inv)
            srec.update(gap_since_last_end_s=None if last_end is None else time.time() - last_end,
                        temps_at_start=temps, baseline_temps=baseline_temps, thermal_extra_wait_s=waited,
                        thermal_recovered=not any(temps.get(k) is not None and v is not None and
                                                  temps[k] > v + tr["max_rise_over_baseline_c"]
                                                  for k, v in baseline_temps.items()))
            if a.preflight:
                pf = os.path.join(a.out, "preflight-%s.txt" % s["name"])
                with open(pf, "w") as f:
                    subprocess.call(["bash", "-c", a.preflight], stdout=f, stderr=subprocess.STDOUT, timeout=300)
            srec["start"] = time.time()
            print("session %s start (devices %s, thermal wait %d s, temps %s)" % (s["name"], devs, waited, temps),
                  flush=True)
            for d in devs:
                unit = os.path.join(a.out, s["name"], d)
                if C.verify(unit):
                    print("  unit %s/%s complete, skipped" % (s["name"], d), flush=True)
                    continue
                for attempt in (1, 2):
                    if monitor.reason:
                        raise SafetyStop(monitor.reason)
                    if os.path.exists(unit):
                        dest = os.path.join(a.out, "_incomplete", "%s-%s.%d" % (s["name"], d, int(time.time())))
                        os.makedirs(os.path.dirname(dest), exist_ok=True)
                        os.rename(unit, dest)
                    os.makedirs(unit)
                    json.dump(dict(session=s, device=d, attempt=attempt, versions=C.versions(inv), started=time.time()),
                              open(os.path.join(unit, "unit.json"), "w"), indent=1)
                    print("  unit %s/%s attempt %d" % (s["name"], d, attempt), flush=True)
                    try:
                        run_unit(matrix, inv, s, d, unit, monitor, state)
                        C.write_manifest(unit)
                        open(os.path.join(unit, "DONE"), "w").close()
                        break
                    except SafetyStop:
                        raise
                    except Exception as exc:
                        with open(os.path.join(a.out, "failures.jsonl"), "a") as f:
                            f.write(json.dumps(dict(session=s["name"], device=d, attempt=attempt, t=time.time(),
                                                    error=repr(exc))) + "\n")
                        print("  FAILED (%s/%s attempt %d): %r" % (s["name"], d, attempt, exc), flush=True)
                        if monitor.reason:
                            raise SafetyStop(monitor.reason)
            srec["end"] = last_end = time.time()
            srec["temps_at_end"] = remote_temps(inv)
            with open(sessions_log, "a") as f:
                f.write(json.dumps(srec) + "\n")
            print("session %s end" % s["name"], flush=True)
    except SafetyStop as exc:
        print("SAFETY STOP: %s" % exc, flush=True)
        rc = 3
    finally:
        monitor.stop()
        kill_load(inv)
    if monitor.reason and rc == 0:
        print("SAFETY STOP: %s" % monitor.reason, flush=True)
        rc = 3
    sys.exit(rc)


if __name__ == "__main__":
    main()
