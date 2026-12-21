"""Task worker (application channel, TCP).  Python >= 3.6, stdlib only.

Every worker hosts the same pre-installed service; binding = choosing the node
per request.  Requests are executed in a process pool (`--slots`, default = CPU
count) so CPU-bound tasks use real cores.  Timestamps (wall clock) recorded per
request: received, execution start, execution end, reply sent.

Control tasks (not queued): `echo` (RTT), `clock` (NTP-style offset probe).
"""
import argparse
import os
import socket
import socketserver
import sys
import threading
from concurrent.futures import ProcessPoolExecutor

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from freshbind.testbed.common import encode, read_request, wall, mono, host_info  # noqa: E402
from freshbind.testbed.apps import run_task  # noqa: E402


def _execute(task, params):
    start, m0 = wall(), mono()
    result = run_task(task, params)
    return start, wall(), result, (mono() - m0) * 1000.0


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
        elif task == "info":
            reply = dict(info=host_info(), slots=self.server.slots, tag=self.server.tag, pid=os.getpid())
        else:
            with self.server.lock:
                self.server.inflight += 1
                queued = self.server.inflight
            try:
                fut = self.server.pool.submit(_execute, task, req.get("params"))
                t_start, t_end, result, exec_ms = fut.result()
                reply = dict(ok=True, result=result, exec_mono_ms=exec_ms)
            except Exception as exc:  # report, never crash the server
                t_start = t_end = wall()
                reply = dict(ok=False, error=repr(exc))
            finally:
                with self.server.lock:
                    self.server.inflight -= 1
            reply.update(t_worker_recv=t_recv, t_exec_start=t_start, t_exec_end=t_end, inflight_at_arrival=queued)
        reply.update(node=self.server.node, req_id=req.get("req_id"), t_worker_send=wall())
        if "t_exec_start" in reply:
            reply["worker_mono_ms"] = (mono() - m_recv) * 1000.0
        self.request.sendall(encode(reply))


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
    args = parser.parse_args()
    server = Server((args.bind, args.port), Handler)
    server.node, server.slots, server.tag = args.node, args.slots, args.tag
    server.pool = ProcessPoolExecutor(args.slots)
    server.lock, server.inflight = threading.Lock(), 0
    server.pool.submit(_execute, "synthetic", dict(iterations=10)).result()  # warm pool
    print("worker %s listening on %s:%d slots=%d" % (args.node, args.bind, args.port, args.slots), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        server.pool.shutdown(wait=False)


if __name__ == "__main__":
    main()
