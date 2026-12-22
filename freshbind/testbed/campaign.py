"""Automated campaign runner (Frente G).  Runs on the desktop (controller host).

- Expands a matrix file into runs; run_id = hash of the canonical run config.
- Execution order is a seeded random permutation, saved to order.json.
- Runs execute strictly one at a time (no concurrent runs on shared hardware).
- Checkpointing: a run is complete iff DONE exists and MANIFEST.sha256 verifies.
  Complete runs are skipped on resume; an incomplete directory is moved to
  `_incomplete/<run_id>.<timestamp>` (never overwritten or deleted).
- Exogenous traces (background-load seeds, request-trace seed) depend on the
  replicate and node, not on the strategy, so comparable strategies replay the
  same traces.
- Failures are appended to failures.jsonl; node stdout/stderr is streamed back
  over SSH (nothing written on node storage, SD-card friendly).
- Software versions (git commit, Python per node) recorded per run.

Inventory (JSON, kept out of git if it contains anything sensitive):
 {"controller_host": "192.0.2.10", "python": "python3", "repo": ".",
  "nodes": [{"name": "mist", "ssh": "ROS" | null, "host": "...", "port": 7100,
             "python": "python3", "repo": "~/SBRC2027", "cores": "0-1", "speed": 1.0}]}
Use SSH aliases from ~/.ssh/config; no credentials are stored here.
"""
import argparse
import hashlib
import itertools
import json
import os
import random
import shlex
import shutil
import signal
import subprocess
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
TB = "freshbind/testbed"
CLAUDE_KEY = "FRESHBIND_ANTHROPIC_API_KEY"


def check_claude(runs, inv, max_calls, key, dry):
    paid = [run for run in runs if run["policy"] == "claude"]
    if not paid:
        return
    total = 0
    for run in paid:
        cap = run.get("claude_max_calls")
        if type(cap) is not int or cap < 1:
            raise ValueError("positive claude_max_calls required per Claude run")
        total += cap
        if run.get("llm_url") or run.get("llm_fallback", "round_robin") != "round_robin":
            raise ValueError("Claude requires the fixed API endpoint and round_robin fallback")
        if run.get("llm_info") == "uncertainty" and not run.get("local_descriptor"):
            raise ValueError("enable local_descriptor for uncertainty")
        if any(run.get(k) for k in ("extra_delay_ms", "decision_delay_s", "loss")):
            raise ValueError("Claude pilot rejects injected network and decision delays")
    if any(n.get("emulated_rtt_ms") or n.get("telemetry_delay_ms") for n in inv["nodes"]):
        raise ValueError("Claude pilot rejects injected network delays")
    if not dry and (not key.strip() or total > max_calls):
        raise ValueError("set " + CLAUDE_KEY + " and approve the matrix total with --claude-max-calls")



def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def expand(matrix):
    runs = []
    for block in matrix["blocks"]:
        keys = sorted(block["factors"])
        for values in itertools.product(*(block["factors"][k] for k in keys)):
            cfg = dict(matrix.get("fixed", {}))
            cfg.update(block.get("fixed", {}))
            cfg.update(zip(keys, values))
            if "arm" in cfg and "arms" in matrix:          # named arm -> its settings (e.g. policy, fixed_node)
                cfg.update(matrix["arms"][cfg["arm"]])
            for rep in range(block.get("replicates", matrix.get("replicates", 1))):
                run = dict(cfg, block=block["name"], replicate=rep)
                run["run_id"] = hashlib.sha256(canonical(run).encode()).hexdigest()[:12]
                runs.append(run)
    ids = [r["run_id"] for r in runs]
    assert len(ids) == len(set(ids)), "duplicate runs in matrix"
    return runs


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def write_manifest(run_dir):
    lines = []
    for base, _, files in os.walk(run_dir):
        for name in sorted(files):
            if name in ("MANIFEST.sha256", "DONE"):
                continue
            p = os.path.join(base, name)
            lines.append("%s  %s" % (sha256(p), os.path.relpath(p, run_dir)))
    with open(os.path.join(run_dir, "MANIFEST.sha256"), "w") as f:
        f.write("\n".join(sorted(lines, key=lambda l: l[66:])) + "\n")


def verify(run_dir):
    m = os.path.join(run_dir, "MANIFEST.sha256")
    if not (os.path.exists(os.path.join(run_dir, "DONE")) and os.path.exists(m)):
        return False
    for line in open(m):
        if line.strip():
            digest, rel = line.rstrip("\n").split("  ", 1)
            p = os.path.join(run_dir, rel)
            if not os.path.exists(p) or sha256(p) != digest:
                return False
    return True


class Proc(object):
    def __init__(self, cmd, log_path, node=None, claude_key=None):
        self.log = open(log_path, "w")
        if node is None or not node.get("ssh"):
            self.cmd = cmd
        else:  # repo path may start with ~ : leave it unquoted for remote shell expansion
            remote = "cd %s && exec %s" % (node.get("repo", "."), " ".join(shlex.quote(c) for c in cmd))
            self.cmd = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "-o", "LogLevel=ERROR",
                        node["ssh"], remote]
        env = os.environ.copy()
        env.pop(CLAUDE_KEY, None)
        if claude_key and node is None:
            env[CLAUDE_KEY] = claude_key
        self.p = subprocess.Popen(self.cmd, env=env, stdout=self.log, stderr=subprocess.STDOUT, cwd=ROOT,
                                  start_new_session=True)

    def stop(self, sig=signal.SIGTERM):
        if self.p.poll() is None:
            try:
                os.killpg(self.p.pid, sig)
            except ProcessLookupError:
                pass

    def wait(self, timeout):
        try:
            return self.p.wait(timeout)
        except subprocess.TimeoutExpired:
            self.stop()
            try:
                return self.p.wait(5)
            except subprocess.TimeoutExpired:
                self.stop(signal.SIGKILL)
                return self.p.wait()
        finally:
            self.log.close()


def node_cmd(node, inv, module, args, duration=None):
    py = node.get("python", "python3")
    if not node.get("ssh"):
        py = os.path.expanduser(py)
    base = []
    if duration is not None:
        base += ["timeout", "--signal=INT", str(int(duration))]
    local = not node.get("ssh")
    if node.get("cores") and local:
        base += ["taskset", "-c", node["cores"]]
        if module in ("agent.py", "truth.py"):
            args = list(args) + ["--cpus", node["cores"]]
    # Remote paths are relative to node["repo"] (Proc prepends `cd <repo> &&`).
    return base + [py, os.path.join(TB, module)] + [str(a) for a in args]


STALE = "freshbind/testbed/(agent|truth|loadgen|worker).py"


def cleanup_stale(inv, log_path):
    """Run isolation: stop leftover node components (previous runs/probes) and log what was found."""
    with open(log_path, "w") as log:
        for n in inv["nodes"]:
            if n.get("ssh"):
                cmd = ["ssh", "-o", "BatchMode=yes", "-o", "LogLevel=ERROR", n["ssh"],
                       "pgrep -af '%s'; pkill -INT -f '%s'; sleep 3; pkill -KILL -f '%s'; true" % (STALE, STALE, STALE)]
            else:
                cmd = ["bash", "-c", "pgrep -af '%s'; pkill -INT -f '%s'; sleep 3; pkill -KILL -f '%s'; true"
                       % (STALE, STALE, STALE)]
            log.write("## %s\n" % n["name"])
            log.flush()
            subprocess.call(cmd, stdout=log, stderr=subprocess.STDOUT, timeout=60)
            if not n.get("ssh"):
                break  # local pkill covers every local node


def verify_workers(inv, tag, timeout=30.0):
    """Refuse to start requests unless every worker answering is this run's worker."""
    sys.path.insert(0, ROOT)
    from freshbind.testbed.common import send_request
    deadline = time.time() + timeout
    pending = {n["name"]: n for n in inv["nodes"]}
    last = {}
    while pending and time.time() < deadline:
        for name, n in list(pending.items()):
            try:
                r = send_request(n["host"], int(n["port"]), dict(task="info"), timeout=5)
                last[name] = r.get("tag")
                if r.get("tag") == tag:
                    del pending[name]
            except Exception as exc:
                last[name] = repr(exc)
        time.sleep(1)
    if pending:
        raise RuntimeError("worker isolation check failed: %s" % {k: last.get(k) for k in pending})


def git_commit():
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, universal_newlines=True).strip()
    except Exception:
        return None


def execute(run, inv, run_dir, dry=False, claude_key=None):
    ports = inv.get("ports", {})
    ctl_host = inv["controller_host"]
    tport, oport, rport, truth_port = (ports.get("telemetry", 7200), ports.get("oracle", 7201),
                                       ports.get("request", 7000), ports.get("truth", 7300))
    warm, dur, cool = run.get("warmup_s", 30), run["duration_s"], run.get("cooldown_s", 10)
    total = warm + dur + cool + 30
    # Optional aligned start: background load and requests start at t0, a multiple of align_start_s,
    # so the phase between load schedule, telemetry grid (wall-clock aligned) and arrivals is the same
    # in every run of a block.
    align = float(run.get("align_start_s", 0) or 0)
    t0 = None
    if align:
        t0 = (int((time.time() + 25) // align) + 1) * align
        total += int(t0 - time.time()) + 1
    nodes_file = os.path.join(run_dir, "nodes.json")
    with open(nodes_file, "w") as f:
        json.dump([dict(name=n["name"], host=n["host"], port=n["port"], speed=n.get("speed", 1.0),
                        slots=n.get("slots") or n.get("ncpu", 1), rtt_ms=n.get("rtt_ms", 0.0),
                        us_per_point=n.get("us_per_point"), emulated_rtt_ms=n.get("emulated_rtt_ms", 0.0),
                        probe=bool(n.get("probe")), probe_port=n.get("probe_port"))
                   for n in inv["nodes"]], f, indent=1)
    exo = run.get("exo_seed", 1000 + run["replicate"])
    plan = []
    plan.append(("truth-server", [os.path.expanduser(inv.get("python", sys.executable)), os.path.join(TB, "truth.py"), "serve",
                                  "--port", truth_port, "--outdir", os.path.join(run_dir, "truth"),
                                  "--forward", "127.0.0.1:%d" % oport], None, None))
    plan.append(("controller", [os.path.expanduser(inv.get("python", sys.executable)), os.path.join(TB, "controller.py"),
                                "--nodes", nodes_file, "--policy", run["policy"], "--outdir", run_dir,
                                "--telemetry-port", tport, "--oracle-port", oport, "--request-port", rport,
                                "--decision-delay", run.get("decision_delay_s", 0.0),
                                "--risk-lambda", run.get("risk_lambda", 1.0),
                                "--inflight-weight", run.get("inflight_weight", run.get("inflight_pp", 0.0)),
                                "--seed", exo, "--duration", total]
                 + (["--fixed-node", run["fixed_node"]] if run.get("fixed_node") else [])
                 + (["--compensate-delay"] if run.get("compensate_delay") else [])
                 + (["--refresh", run["refresh"], "--interval", run["interval_s"],
                     "--refresh-every", run.get("refresh_every", 4),
                     "--refresh-age-frac", run.get("refresh_age_frac", 0.5),
                     "--probe-timeout-ms", run.get("probe_timeout_ms", 100.0)] if run.get("refresh") else [])
                 + (["--llm-url", inv["ollama_url"]] if run["policy"] in ("llm", "ollama_paired") and "llm_url" not in run
                    and inv.get("ollama_url") else [])
                 + (["--claude-max-calls", run["claude_max_calls"]] if run["policy"] == "claude" else [])
                 + sum((["--" + k.replace("_", "-"), run[k]] for k in ("llm_url", "llm_model", "llm_info",
                                                                       "llm_timeout", "llm_fallback") if k in run), []),
                 None, None))
    for i, n in enumerate(inv["nodes"]):
        plan.append(("worker-" + n["name"], node_cmd(n, inv, "worker.py", ["--node", n["name"], "--port", n["port"],
                                                                         "--tag", run["run_id"],
                                                                         "--slots", n.get("slots", 0) or
                                                                         n.get("ncpu", 1)], total), n, None))
        plan.append(("truth-" + n["name"], node_cmd(n, inv, "truth.py", ["send", "--node", n["name"], "--server",
                                                                       "%s:%d" % (ctl_host, truth_port),
                                                                       "--duration", total - 10], total), n, None))
        plan.append(("agent-" + n["name"], node_cmd(n, inv, "agent.py", [
            "--node", n["name"], "--controller", "%s:%d" % (ctl_host, tport), "--interval", run["interval_s"],
            "--phase", (i + 0.5) / len(inv["nodes"]), "--loss", run.get("loss", 0.0),
            "--extra-delay-ms", float(run.get("extra_delay_ms", 0.0)) + float(n.get("telemetry_delay_ms", 0.0)),
            "--seed", exo,
            "--duration", total - 10] + (["--local-descriptor"] if run.get("local_descriptor") else [])
            + (["--probe-port", n["probe_port"], "--probe-delay-ms", run.get("probe_delay_ms", 0.0)]
               if run.get("refresh") and n.get("probe") and n.get("probe_port") else []),
            total), n, None))
        if run.get("load_generator") == "e06b":
            dyn, level, amp = run["e06b_load"][n["name"]]
            plan.append(("loadgen-" + n["name"], node_cmd(n, inv, "loadgen.py", [
                "--generator", "e06b", "--profile", dyn, "--intensity", level, "--amp-pp", amp,
                "--device", n["name"], "--seed", exo * 100 + i, "--duration", warm + dur + cool]
                + (["--start-at", "%.3f" % t0] if t0 else [])
                + (["--cpus", n["cores"]] if n.get("cores") and not n.get("ssh") else []), total), n, "start"))
        elif run.get("intensity", 0) > 0:
            plan.append(("loadgen-" + n["name"], node_cmd(n, inv, "loadgen.py", [
                "--profile", run["profile"], "--intensity", run["intensity"], "--seed", exo * 100 + i,
                "--duration", warm + dur + cool, "--procs", n.get("ncpu", 1),
                "--generator", run.get("load_generator", "v0")]
                + (["--cpus", n["cores"]] if n.get("cores") and not n.get("ssh") else []), total), n, "start"))
    reqgen = [os.path.expanduser(inv.get("python", sys.executable)), os.path.join(TB, "reqgen.py"), "--controller",
              "127.0.0.1:%d" % rport, "--rate", run["rate"], "--duration", dur, "--demand", run["demand"],
              "--seed", exo, "--log", os.path.join(run_dir, "requests.jsonl")] + \
        (["--deadlines-json", os.path.join(ROOT, run["deadlines"])] if run.get("deadlines") else []) + \
        (["--arrivals", run["arrivals"]] if run.get("arrivals") else []) + \
        (["--start-at", "%.3f" % (t0 + warm)] if t0 else [])
    with open(os.path.join(run_dir, "plan.json"), "w") as f:
        json.dump(dict(run=run, plan=[(n, [str(c) for c in cmd]) for n, cmd, _, _ in plan],
                       reqgen=[str(c) for c in reqgen], t0=t0), f, indent=1)
    if dry:
        return
    os.makedirs(os.path.join(run_dir, "logs"), exist_ok=True)
    cleanup_stale(inv, os.path.join(run_dir, "logs", "preflight.log"))
    procs = []
    try:
        for name, cmd, node, _ in plan:
            secret = claude_key if name == "controller" and run["policy"] == "claude" else None
            procs.append((name, Proc([str(c) for c in cmd], os.path.join(run_dir, "logs", name + ".log"),
                                     node, claude_key=secret)))
            time.sleep(0.3)
        verify_workers(inv, run["run_id"])
        if t0:
            time.sleep(max(0.0, t0 + warm - 2 - time.time()))      # reqgen itself waits for --start-at
        else:
            time.sleep(3 + warm)
        rq = Proc([str(c) for c in reqgen], os.path.join(run_dir, "logs", "reqgen.log"))
        code = rq.wait(dur + 600)
        if code != 0:
            raise RuntimeError("reqgen exit %s" % code)
        time.sleep(cool)
    finally:
        # Remote components: SIGINT them on the node so they exit cleanly and their final
        # stdout (e.g. agent overhead summary) still reaches the desktop through SSH.
        for n in inv["nodes"]:
            if n.get("ssh"):
                subprocess.call(["ssh", "-o", "BatchMode=yes", "-o", "LogLevel=ERROR", n["ssh"],
                                 "pkill -INT -f 'freshbind/testbed/(agent|truth|loadgen|worker).py' || true"],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
        for name, p in reversed(procs):
            if not (p.cmd and p.cmd[0] == "ssh"):
                p.stop(signal.SIGINT)
        for name, p in procs:
            p.wait(20)


def versions(inv):
    out = dict(git_commit=git_commit(), controller_python=sys.version.split()[0], nodes={})
    for n in inv["nodes"]:
        cmd = [n.get("python", "python3"), "-c", "import sys,platform;print(sys.version.split()[0],platform.platform())"]
        if n.get("ssh"):
            cmd = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", n["ssh"], " ".join(cmd[:2]) + " " +
                   shlex.quote(cmd[2])]
        try:
            out["nodes"][n["name"]] = subprocess.check_output(cmd, universal_newlines=True, timeout=20).strip()
        except Exception as exc:
            out["nodes"][n["name"]] = "unavailable: %r" % (exc,)
    return out


def main():
    parser = argparse.ArgumentParser()
    claude_key = os.environ.pop(CLAUDE_KEY, "")
    parser.add_argument("--claude-max-calls", type=int, default=0,
                        help="approve at most this many requests per invocation (matrix sum)")
    parser.add_argument("--matrix", required=True)
    parser.add_argument("--inventory", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--max-runs", type=int, default=0)
    args = parser.parse_args()
    matrix = json.load(open(args.matrix))
    inv = json.load(open(args.inventory))
    runs = expand(matrix)
    check_claude(runs, inv, args.claude_max_calls, claude_key, args.dry_run)
    order = list(runs)
    rnd = random.Random(matrix.get("order_seed", 0))
    if matrix.get("explicit_order"):
        # registered sequence of [block, arm] pairs (e.g. a Williams design); every run exactly once
        key = {(r["block"], r["arm"]): r for r in runs}
        order = [key[(b, a)] for b, a in matrix["explicit_order"]]
        assert len(order) == len(runs) == len(set(r["run_id"] for r in order)), "explicit_order must cover every run once"
    elif matrix.get("order_within_blocks"):
        # blocks in random order, runs randomised within each block (paired comparisons stay adjacent)
        names = [b["name"] for b in matrix["blocks"]]
        rnd.shuffle(names)
        order = []
        for name in names:
            group = [r for r in runs if r["block"] == name]
            rnd.shuffle(group)
            order += group
    else:
        rnd.shuffle(order)
    os.makedirs(args.out, exist_ok=True)
    order_path = os.path.join(args.out, "order.json")
    if os.path.exists(order_path):
        saved = json.load(open(order_path))
        assert saved == [r["run_id"] for r in order], "matrix/order changed: use a new --out directory"
    else:
        with open(order_path, "w") as f:
            json.dump([r["run_id"] for r in order], f, indent=1)
        shutil.copy(args.matrix, os.path.join(args.out, "matrix.json"))
    print("%d runs (%s)" % (len(order), args.out), flush=True)
    done = 0
    for k, run in enumerate(order):
        run_dir = os.path.join(args.out, run["run_id"])
        if verify(run_dir):
            print("[%d/%d] %s complete, skipped" % (k + 1, len(order), run["run_id"]), flush=True)
            continue
        if os.path.exists(run_dir):
            dest = os.path.join(args.out, "_incomplete", "%s.%d" % (run["run_id"], int(time.time())))
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.move(run_dir, dest)
        os.makedirs(run_dir)
        with open(os.path.join(run_dir, "run.json"), "w") as f:
            json.dump(dict(run=run, order_index=k, versions=versions(inv), started=time.time()), f, indent=1)
        print("[%d/%d] %s %s" % (k + 1, len(order), run["run_id"], canonical(run)), flush=True)
        try:
            execute(run, inv, run_dir, dry=args.dry_run, claude_key=claude_key)
            if not args.dry_run:
                write_manifest(run_dir)
                open(os.path.join(run_dir, "DONE"), "w").close()
        except Exception as exc:
            with open(os.path.join(args.out, "failures.jsonl"), "a") as f:
                f.write(json.dumps(dict(run_id=run["run_id"], t=time.time(), error=repr(exc))) + "\n")
            print("  FAILED: %r" % (exc,), flush=True)
        done += 1
        if args.max_runs and done >= args.max_runs:
            break


if __name__ == "__main__":
    main()
