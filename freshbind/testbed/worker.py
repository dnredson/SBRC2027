"""Task worker (application channel, TCP).  Python >= 3.6, stdlib only.

Every worker hosts the same pre-installed service; binding = choosing the node
per request.  Requests are executed in a process pool (`--slots`, default = CPU
count) so CPU-bound tasks use real cores.  Timestamps (wall clock) recorded per
request: received, execution start, execution end, reply sent.

Control tasks (not queued): `echo` (RTT), `clock` (NTP-style offset probe), `queue` (queue telemetry:
requests in the worker -- admitted, not yet replied -- with arrival/completion counters, the time integral
of that count and its peak since the previous `queue` read; read by the local agent, not by the controller).

--queue-detail (optional, continuum-v2): requests go to the pool immediately (the pool's internal FIFO queue is
preserved: no admission gate); each pool child writes a tiny start/end record of the job it is running to its own
file in a private tmpfs directory (/dev/shm), so WAITING, RUNNING and ENDED (finished, reply in transit) are
OBSERVED at every `queue` read, not inferred from min(n, slots).  The `queue` reply then also carries `detail` =
class counts, running elapsed times and the causal remaining-work estimates of freshbind.continuum.workest (model
updated only at completions).  Without the flag the worker behaves exactly as before.  Request class =
req["klass"] if given, else "<task>:<points>".  (v1 of this mode used an explicit FIFO gate; the 22/12 smoke test
measured +4-8 ms of latency from the hand-off, hence this design.)
"""
import argparse
import os
import socket
import socketserver
import sys
import threading
import time
from concurrent.futures import ProcessPoolExecutor

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from freshbind.testbed.common import encode, read_request, wall, mono, host_info  # noqa: E402
from freshbind.testbed.apps import run_task  # noqa: E402
try:  # continuum-v2 queue detail (remaining-work telemetry); absent in older deployments
    from freshbind.continuum.workest import QueueDetail  # noqa: E402
except ImportError:  # pragma: no cover
    QueueDetail = None
try:  # continuum-v2 identity (hashed boot/machine ids, service code hash); absent in older deployments
    from freshbind.continuum.guards import host_identity as _identity, apps_sha as _apps_sha  # noqa: E402
except ImportError:  # pragma: no cover
    _identity = _apps_sha = None


def _current_cpu():
    """Core this process last ran on (/proc/self/stat field 39); None if unavailable."""
    try:
        with open("/proc/self/stat") as f:
            data = f.read()
        return int(data[data.rindex(")") + 2:].split()[36])
    except (OSError, ValueError, IndexError):
        return None


def _allowed(pid):
    """Cpus_allowed_list of a process, read from /proc (independent of the Python call that set it)."""
    try:
        with open("/proc/%d/status" % pid) as f:
            for line in f:
                if line.startswith("Cpus_allowed_list:"):
                    return line.split(":", 1)[1].strip()
    except OSError:
        return None
    return None


def _execute(task, params):
    """Runs in a pool child.  Returns wall start/end, result, monotonic execution time, and the
    calibration instrumentation (process CPU time, child monotonic start/end on the node's
    CLOCK_MONOTONIC, shared with the parent, core at start/end, affinity, pid)."""
    cpu_start = _current_cpu()
    start, m0, c0 = wall(), mono(), time.process_time()
    result = run_task(task, params)
    c1, m1 = time.process_time(), mono()
    end = wall()
    inst = dict(exec_cpu_ms=(c1 - c0) * 1000.0, child_mono_start=m0, child_mono_end=m1,
                cpu_at_start=cpu_start, cpu_at_end=_current_cpu(), child_pid=os.getpid(),
                child_allowed=_allowed(os.getpid()))
    return start, end, result, (m1 - m0) * 1000.0, inst


_TRACK_FD = {}


def _track(track_dir, state, token):
    """Child side: overwrite this child's record '<state>,<token>,<mono>,<token>' (fixed width, one pwrite)."""
    fd = _TRACK_FD.get(track_dir)
    if fd is None:
        fd = os.open(os.path.join(track_dir, str(os.getpid())), os.O_WRONLY | os.O_CREAT, 0o600)
        _TRACK_FD[track_dir] = fd
    rec = ("%s,%d,%.6f,%d" % (state, token, mono(), token)).ljust(63) + "\n"
    os.pwrite(fd, rec.encode(), 0)


def _execute_tracked(task, params, token, track_dir):
    _track(track_dir, "S", token)
    try:
        return _execute(task, params)
    finally:
        _track(track_dir, "E", token)


def read_tracks(track_dir):
    """Parent side: {token: (state, mono, child_pid)} from the children's records (torn records are skipped)."""
    out = {}
    try:
        names = os.listdir(track_dir)
    except OSError:
        return out
    for name in names:
        try:
            with open(os.path.join(track_dir, name), "rb") as f:
                parts = f.read(64).decode().strip().split(",")
            state, tok, t, tok2 = parts[0], int(parts[1]), float(parts[2]), int(parts[3])
        except (OSError, ValueError, IndexError, UnicodeDecodeError):
            continue
        if tok == tok2 and state in ("S", "E"):
            out[tok] = (state, t, int(name))
    return out


def _child_pids(server):
    procs = getattr(server.pool, "_processes", None) or {}
    return sorted(procs)


def set_affinity(server, cores):
    """M1/M2 contention mechanism: set the affinity of the worker and of every pool child, then verify it
    by reading /proc/<pid>/status.  cores=None restores the affinity the worker started with."""
    target = set(server.base_affinity if cores is None else cores)
    pids = [os.getpid()] + _child_pids(server)
    for pid in pids:
        os.sched_setaffinity(pid, target)
    return dict(requested=sorted(target), pids={str(p): _allowed(p) for p in pids}, n_children=len(pids) - 1)


class QueueStats(object):
    """Requests in the worker (n), counted at receive and at reply; FIFO pool so running = min(n, slots).
    The integral of n over time and its peak let a reader derive the time-averaged and peak queue over
    the interval between two reads, so short bursts between agent samples are not lost."""

    def __init__(self, slots):
        self.slots, self.lock = slots, threading.Lock()
        self.n = self.arrivals = self.completions = self.peak = 0
        self.area = 0.0                         # integral of n dt (request-seconds), monotone
        self.t_last = mono()
        self.svc_ewma_ms, self.svc_n = None, 0

    def _advance(self, now):
        self.area += self.n * (now - self.t_last)
        self.t_last = now

    def arrive(self, hook=None):
        with self.lock:
            self._advance(mono())
            self.n += 1
            self.arrivals += 1
            self.peak = max(self.peak, self.n)
            if hook is not None:                # request-table update atomic with the count
                hook()
            return self.n

    def depart(self, exec_ms=None, hook=None):
        with self.lock:
            self._advance(mono())
            self.n -= 1
            self.completions += 1
            if hook is not None:
                hook()
            if exec_ms is not None:
                self.svc_n += 1
                self.svc_ewma_ms = exec_ms if self.svc_ewma_ms is None else 0.2 * exec_ms + 0.8 * self.svc_ewma_ms

    def read(self, detail=None):
        with self.lock:
            now = mono()
            self._advance(now)
            if detail is not None:
                with detail[1]:
                    t0 = mono()
                    if len(detail) > 2:          # child start/end records -> observed running/ended
                        detail[0].observe(read_tracks(detail[2]))
                    det = detail[0].snapshot(now)
                    det["read_us"] = (mono() - t0) * 1e6
            out = dict(n=self.n, running=min(self.n, self.slots), waiting=max(0, self.n - self.slots),
                       slots=self.slots, arrivals=self.arrivals, completions=self.completions,
                       area=self.area, peak=self.peak, mono=now, svc_ewma_ms=self.svc_ewma_ms, svc_n=self.svc_n)
            self.peak = self.n                  # peak since this read
            if detail is not None:
                out["detail"] = det
                out["running"], out["waiting"] = det["n_run"], det["n_wait"]   # observed, not min(n, slots)
            return out


class Handler(socketserver.BaseRequestHandler):
    def handle(self):
        t_recv = wall()
        m_recv = mono()
        req = read_request(self.request)
        if req is None:
            return
        task = req.get("task")
        if task == "echo":
            reply = dict(t_recv=t_recv, t_send=wall())
        elif task == "clock":
            reply = dict(t2=t_recv, t3=wall())
        elif task == "queue":
            reply = dict(queue=self.server.qstats.read(getattr(self.server, "detail", None)), t_recv=t_recv)
        elif task == "info":
            reply = dict(info=host_info(), slots=self.server.slots, tag=self.server.tag, pid=os.getpid(),
                         affinity={str(p): _allowed(p) for p in [os.getpid()] + _child_pids(self.server)})
            if _identity is not None:
                reply.update(identity=_identity(), apps_sha256=_apps_sha())
        elif task == "affinity":
            try:
                params = req.get("params") or {}
                reply = dict(ok=True, **set_affinity(self.server, params.get("cores")))
            except Exception as exc:
                reply = dict(ok=False, error=repr(exc))
        else:
            with self.server.lock:
                self.server.inflight += 1
                queued = self.server.inflight
            exec_ms = None
            det = getattr(self.server, "detail", None)
            rid = klass = None
            if det is not None:
                params = req.get("params") or {}
                klass = req.get("klass") or "%s:%s" % (task, params.get("points"))
                with det[1]:
                    self.server.token += 1
                    rid = self.server.token

                def admit():
                    with det[1]:
                        det[0].admit(rid, klass, mono())
                self.server.qstats.arrive(admit)
            else:
                self.server.qstats.arrive()
            try:
                m_submit = mono()
                if det is not None:
                    fut = self.server.pool.submit(_execute_tracked, task, req.get("params"), rid, det[2])
                else:
                    fut = self.server.pool.submit(_execute, task, req.get("params"))
                t_start, t_end, result, exec_ms, inst = fut.result()
                reply = dict(ok=True, result=result, exec_mono_ms=exec_ms, **inst)
                exec_ms = float(exec_ms)
                # same clock domain (node CLOCK_MONOTONIC): receive -> child start, child end -> parent resumes
                reply["queue_mono_ms"] = (inst["child_mono_start"] - m_recv) * 1000.0
                reply["pool_submit_mono_ms"] = (inst["child_mono_start"] - m_submit) * 1000.0
                reply["return_mono_ms"] = (mono() - inst["child_mono_end"]) * 1000.0
            except Exception as exc:  # report, never crash the server
                t_start = t_end = wall()
                reply = dict(ok=False, error=repr(exc))
            finally:
                with self.server.lock:
                    self.server.inflight -= 1
                if det is not None:
                    def finish(x=exec_ms):
                        with det[1]:
                            det[0].finish(rid, x, mono())
                    self.server.qstats.depart(exec_ms, finish)
                else:
                    self.server.qstats.depart(exec_ms)
            # inflight_at_arrival INCLUDES this request (kept for compatibility); ahead_at_arrival excludes it
            reply.update(t_worker_recv=t_recv, t_exec_start=t_start, t_exec_end=t_end, inflight_at_arrival=queued,
                         ahead_at_arrival=queued - 1)
            if klass is not None:
                reply["klass"] = klass
        reply.update(node=self.server.node, req_id=req.get("req_id"), t_worker_send=wall())
        if "t_exec_start" in reply:
            reply["worker_mono_ms"] = (mono() - m_recv) * 1000.0
        self.request.sendall(encode(reply))


def setup_detail(server, enabled, window=200):
    """Attach the optional request table: server.detail = (QueueDetail, Lock, track_dir) or None."""
    server.detail = None
    if enabled:
        if QueueDetail is None:
            raise SystemExit("--queue-detail needs freshbind.continuum.workest")
        import tempfile
        from freshbind.continuum.workest import ServiceModel
        base = "/dev/shm" if os.path.isdir("/dev/shm") else None
        track_dir = tempfile.mkdtemp(prefix="freshbind-track-", dir=base)
        server.detail = (QueueDetail(server.slots, ServiceModel(window)), threading.Lock(), track_dir)
        server.token = 0


def cleanup_detail(server):
    """Remove this worker's own ephemeral IPC records (tmpfs) at shutdown."""
    det = getattr(server, "detail", None)
    if det is not None:
        import shutil
        shutil.rmtree(det[2], ignore_errors=True)


class Server(socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True
    daemon_threads = True
    request_queue_size = 256


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--node", required=True)
    parser.add_argument("--bind", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=7100)
    parser.add_argument("--slots", type=int, default=os.cpu_count())
    parser.add_argument("--tag", default="", help="run identifier, checked by the campaign runner")
    parser.add_argument("--queue-detail", action="store_true", help="FIFO gate + remaining-work telemetry")
    parser.add_argument("--model-window", type=int, default=200, help="completed samples kept per class")
    args = parser.parse_args()
    server = Server((args.bind, args.port), Handler)
    server.node, server.slots, server.tag = args.node, args.slots, args.tag
    server.pool = ProcessPoolExecutor(args.slots)
    server.lock, server.inflight = threading.Lock(), 0
    server.qstats = QueueStats(args.slots)
    setup_detail(server, args.queue_detail, args.model_window)
    server.base_affinity = sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else []
    # warm (and spawn) every pool child, so that affinity changes reach all of them
    futs = [server.pool.submit(_execute, "synthetic", dict(iterations=10)) for _ in range(4 * args.slots)]
    for f in futs:
        f.result()
    print("worker %s listening on %s:%d slots=%d" % (args.node, args.bind, args.port, args.slots), flush=True)
    def _term(signum, frame):
        raise KeyboardInterrupt()
    import signal
    signal.signal(signal.SIGTERM, _term)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        cleanup_detail(server)
        server.server_close()
        server.pool.shutdown(wait=False)


if __name__ == "__main__":
    main()
