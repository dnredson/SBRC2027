"""Local monitoring agent (telemetry channel, UDP).  Python >= 3.6, stdlib only.

Samples local CPU utilisation at `--sample-hz` and, on a periodic grid with a
configurable phase, transmits the most recent completed sample to the
controller (scenario A: the controller only sees transmitted samples).

Emulated impairments (application level, seeded, no root/tc required):
  --loss p           drop each message with probability p
  --extra-delay-ms d hold each message d ms before transmission
The message carries sample_ts (when the value was measured) and send_ts (the
nominal send instant); the controller records recv_ts.  Agent CPU time is
reported in every message to quantify monitoring overhead.

Selective refresh (optional, --probe-port): a UDP request/response endpoint that
returns the most recent completed sample (value, sample_ts, sample_seq) on demand.
--probe-delay-ms holds each reply (emulated extra round-trip delay of the probe path).
Every sample has a monotone sample_seq, also carried by the periodic messages, so the
controller can detect repeated samples and never regress to an older measurement.
"""
import argparse
import heapq
import json
import os
import random
import signal
import socket
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from freshbind.testbed.common import (CpuSampler, parse_cpus, process_cpu_seconds, read_freq_khz,  # noqa: E402
                                      read_temperature_c, read_throttled, wall, parse_hostport)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--node", required=True)
    parser.add_argument("--controller", required=True, help="host:port (UDP telemetry)")
    parser.add_argument("--interval", type=float, default=5.0)
    parser.add_argument("--phase", type=float, default=0.0, help="fraction of interval in [0,1)")
    parser.add_argument("--sample-hz", type=float, default=4.0)
    parser.add_argument("--loss", type=float, default=0.0)
    parser.add_argument("--extra-delay-ms", type=float, default=0.0)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--duration", type=float, default=0.0, help="0 = run forever")
    parser.add_argument("--cpus", default="", help="CPU subset to measure (local emulation), e.g. 4,5-6")
    parser.add_argument("--local-descriptor", action="store_true",
                        help="attach the scenario-B local descriptor (D(tau) curves + 60 s statistics)")
    parser.add_argument("--aux-every", type=float, default=5.0, help="seconds between temp/freq/throttle reads")
    parser.add_argument("--probe-port", type=int, default=0, help="UDP probe endpoint (0 = disabled)")
    parser.add_argument("--probe-delay-ms", type=float, default=0.0, help="emulated extra probe round-trip delay")
    args = parser.parse_args()

    dest = parse_hostport(args.controller)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    rnd = random.Random("%s-%d" % (args.node, args.seed))
    sampler = CpuSampler(parse_cpus(args.cpus))
    local = None
    if args.local_descriptor:
        from freshbind.causal_features import LocalDescriptor
        local = LocalDescriptor(sample_s=1.0 / args.sample_hz)
    period = 1.0 / args.sample_hz
    latest = [None]                     # (sample_ts, cpu, sample_seq); replaced atomically
    aux = dict(temp_c=None, freq_khz=None, throttled=None)
    last_aux = 0.0
    pending, cv = [], threading.Condition()
    stats = dict(seq=0, sent=0, dropped=0, samples=0, probes=0, probe_bytes_in=0, probe_bytes_out=0)
    start = wall()
    epoch = start - (start % args.interval) + args.phase * args.interval
    next_send = epoch + args.interval if epoch <= start else epoch
    next_sample = start + period
    stop = [False]
    halt = [False]

    def on_signal(signum, frame):  # graceful: a 2nd signal must not interrupt cleanup
        halt[0] = True
    signal.signal(signal.SIGINT, on_signal)
    signal.signal(signal.SIGTERM, on_signal)

    def sender():
        while True:
            with cv:
                while not pending and not stop[0]:
                    cv.wait()
                if stop[0] and not pending:
                    return
                due, _, payload = pending[0]
                delay = due - wall()
                if delay > 0:
                    cv.wait(delay)
                    continue
                heapq.heappop(pending)
            sock.sendto(payload, dest)

    thread = threading.Thread(target=sender, daemon=True)
    thread.start()

    def probe_server():
        ps = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        ps.bind(("0.0.0.0", args.probe_port))
        ps.settimeout(0.5)
        while not stop[0]:
            try:
                data, addr = ps.recvfrom(4096)
            except socket.timeout:
                continue
            t_recv = wall()
            try:
                req = json.loads(data.decode())
            except ValueError:
                continue
            cur = latest[0]
            reply = dict(node=args.node, probe_id=req.get("probe_id"), t_agent_recv=t_recv,
                         probe_delay_ms=args.probe_delay_ms)
            if cur is not None:
                reply.update(sample_ts=cur[0], cpu=cur[1], sample_seq=cur[2])
            stats["probes"] += 1
            stats["probe_bytes_in"] += len(data)

            def send(reply=reply, addr=addr):
                reply["t_agent_send"] = wall()
                out = json.dumps(reply, separators=(",", ":")).encode()
                stats["probe_bytes_out"] += len(out)
                ps.sendto(out, addr)
            if args.probe_delay_ms > 0:
                threading.Timer(args.probe_delay_ms / 1000.0, send).start()
            else:
                send()

    if args.probe_port:
        threading.Thread(target=probe_server, daemon=True).start()
    try:
        while not halt[0] and (not args.duration or wall() - start < args.duration):
            now = wall()
            if now >= next_sample:
                cpu = sampler.sample()
                stats["samples"] += 1
                latest[0] = (now, cpu, stats["samples"])
                if local is not None:
                    local.update(now, cpu)
                next_sample += period
                if now - last_aux >= args.aux_every:
                    aux = dict(temp_c=read_temperature_c(), freq_khz=read_freq_khz(), throttled=read_throttled())
                    last_aux = now
            if now >= next_send:
                cur = latest[0]
                if cur is not None:
                    stats["seq"] += 1
                    msg = dict(node=args.node, seq=stats["seq"], sample_ts=cur[0], cpu=cur[1], sample_seq=cur[2],
                               send_ts=now, interval_s=args.interval, agent_cpu_s=process_cpu_seconds(), **aux)
                    if local is not None:
                        msg["local"] = local.message()
                    if rnd.random() < args.loss:
                        stats["dropped"] += 1
                    else:
                        stats["sent"] += 1
                        with cv:
                            heapq.heappush(pending, (now + args.extra_delay_ms / 1000.0, stats["seq"],
                                                     json.dumps(msg, separators=(",", ":")).encode()))
                            cv.notify()
                next_send += args.interval
            time.sleep(min(0.25, max(0.0, min(next_sample, next_send) - wall())))
    except KeyboardInterrupt:
        pass
    finally:
        with cv:
            stop[0] = True
            cv.notify()
        thread.join(timeout=2 + args.extra_delay_ms / 1000.0)
        print(json.dumps(dict(node=args.node, agent_summary=stats, agent_cpu_s=process_cpu_seconds(),
                              wall_s=wall() - start)), flush=True)


if __name__ == "__main__":
    main()
