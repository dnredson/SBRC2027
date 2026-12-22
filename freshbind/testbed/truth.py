"""Independent ground-truth collector.  Python >= 3.6, stdlib only.

`send` (on each node): samples /proc/stat at --hz in a process separate from
the monitoring agent and streams JSON lines over a dedicated TCP connection to
the desktop.  Nothing is written to the node's storage (SD-card friendly).
`serve` (on the desktop): writes one JSONL per node and can forward the latest
value per node over UDP to the controller's privileged Oracle port.  The Oracle
reference is therefore 'privileged' (near-current truth) but not delay-free.
"""
import argparse
import json
import os
import signal
import socket
import socketserver
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from freshbind.testbed.common import (CpuSampler, PerCoreSampler, parse_cpus, JsonlLog, encode, parse_hostport,  # noqa: E402
                                      read_freq_khz, read_temperature_c, wall)


def send(args):
    host, port = parse_hostport(args.server)
    sampler = CpuSampler(parse_cpus(args.cpus))
    cores = PerCoreSampler() if args.per_core else None
    period = 1.0 / args.hz
    start = wall()
    nxt = start + period
    seq = 0
    halt = [False]

    def on_signal(signum, frame):
        halt[0] = True
    signal.signal(signal.SIGINT, on_signal)
    signal.signal(signal.SIGTERM, on_signal)
    while not halt[0]:
        try:
            with socket.create_connection((host, port), timeout=10) as s:
                s.sendall(encode(dict(hello=args.node)))
                while not halt[0] and (not args.duration or wall() - start < args.duration):
                    time.sleep(max(0.0, nxt - wall()))
                    nxt += period
                    seq += 1
                    rec = dict(node=args.node, seq=seq, ts=wall(), cpu=sampler.sample())
                    if cores is not None:
                        rec["mono"] = time.monotonic()         # node CLOCK_MONOTONIC, same domain as the worker
                        rec["cores"] = cores.sample()
                    if seq % int(max(1, args.hz)) == 0:
                        rec["temp_c"] = read_temperature_c()
                        if cores is not None:
                            rec["freq_khz"] = read_freq_khz()
                    s.sendall(encode(rec))
                return
        except OSError as exc:
            print("truth send error, retrying: %r" % (exc,), file=sys.stderr, flush=True)
            time.sleep(1.0)
            if args.duration and wall() - start >= args.duration:
                return


class _Handler(socketserver.StreamRequestHandler):
    def handle(self):
        srv = self.server
        log = None
        for raw in self.rfile:
            rec = json.loads(raw.decode())
            if "hello" in rec:
                log = JsonlLog(os.path.join(srv.outdir, "truth-%s.jsonl" % rec["hello"]), flush_every=40)
                continue
            rec["recv_ts"] = wall()
            if log:
                log.write(rec)
            if srv.forward:
                srv.udp.sendto(json.dumps(rec).encode(), srv.forward)
        if log:
            log.close()


class _Server(socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True
    daemon_threads = True


def serve(args):
    srv = _Server((args.bind, args.port), _Handler)
    srv.outdir = args.outdir
    os.makedirs(args.outdir, exist_ok=True)
    srv.forward = parse_hostport(args.forward) if args.forward else None
    srv.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    print("truth server on %s:%d -> %s" % (args.bind, args.port, args.outdir), flush=True)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        srv.shutdown()


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd")
    s = sub.add_parser("send")
    s.add_argument("--node", required=True)
    s.add_argument("--server", required=True)
    s.add_argument("--hz", type=float, default=4.0)
    s.add_argument("--duration", type=float, default=0.0)
    s.add_argument("--cpus", default="")
    s.add_argument("--per-core", action="store_true", help="calibration: per-core CPU, monotonic ts, frequency")
    v = sub.add_parser("serve")
    v.add_argument("--bind", default="0.0.0.0")
    v.add_argument("--port", type=int, default=7300)
    v.add_argument("--outdir", required=True)
    v.add_argument("--forward", default="")
    args = parser.parse_args()
    {"send": send, "serve": serve}[args.cmd](args)


if __name__ == "__main__":
    main()
