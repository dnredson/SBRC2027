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

Queue telemetry (optional, --worker-port): at every CPU sample the agent reads the co-located worker's
`queue` control task over loopback TCP and attaches, to periodic messages and probe replies,
  q_n       requests in the worker at the read instant (running + waiting)
  q_wait    waiting for a pool slot;  q_slots
  q_mean    time-averaged q_n since the previous read (from the worker's integral), q_peak its peak
  q_arr, q_done  cumulative arrivals/completions; q_svc_ms  EWMA of measured execution time
  q_ts      wall time of the queue read (may differ from sample_ts by up to the read latency)
  with a worker started with --queue-detail, also (continuum-v2 remaining-work telemetry):
  q_run (observed running), q_end (finished, reply in transit), q_work_ms (conditional-residual estimate), q_work_naive_ms, q_wnext_ms (FIFO wait of
  a new arrival), q_oldest_wait_ms, q_cls (class counts), q_rules, q_est_us / q_read_us (estimation cost),
  q_model_bytes.  Periodic message bytes are counted in agent_summary.bytes_out.
A failed read leaves the fields absent (never fabricated); `q_err` counts failures.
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
                                      read_temperature_c, read_throttled, wall, parse_hostport, send_request)


class QueueReader(object):
    """Reads the local worker's queue counters.  q_mean/q_peak cover the window since the last report
    (mark_sent), computed from the worker's integral, so bursts between samples are not lost."""

    def __init__(self, port, host="127.0.0.1", timeout=0.2, request=None):
        self.errors = 0
        self.request = request or (lambda: send_request(host, port, dict(task="queue"), timeout=timeout))
        self.last = self.sent = None
        self.peak = 0

    def read(self):
        try:
            q = self.request()["queue"]
        except Exception:              # worker absent/slow: no queue fields, never a fabricated value
            self.errors += 1
            return None
        self.last = q
        self.peak = max(self.peak, q["peak"])
        base = self.sent
        dt = None if base is None else q["mono"] - base["mono"]
        mean = (q["area"] - base["area"]) / dt if dt and dt > 0 else float(q["n"])
        out = dict(q_n=q["n"], q_wait=q["waiting"], q_slots=q["slots"], q_mean=round(mean, 4), q_peak=self.peak,
                   q_arr=q["arrivals"], q_done=q["completions"], q_svc_ms=q.get("svc_ewma_ms"), q_ts=wall())
        d = q.get("detail")
        if d is not None:              # remaining-work telemetry (worker --queue-detail); absent otherwise
            out.update(q_run=d["n_run"], q_end=d.get("n_end", 0), q_work_ms=round(d["work_ms"], 2), q_work_naive_ms=round(d["work_naive_ms"], 2),
                       q_wnext_ms=round(d["wait_next_ms"], 2), q_oldest_wait_ms=round(d["oldest_wait_ms"], 1),
                       q_cls=d["classes"], q_rules=d["rules"], q_est_us=round(d["est_us"], 1),
                       q_read_us=round(d.get("read_us", 0.0), 1), q_model_bytes=d["model_bytes"])
        return out

    def mark_sent(self):
        """Start a new report window at the last read."""
        if self.last is not None:
            self.sent, self.peak = self.last, self.last["n"]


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
    parser.add_argument("--worker-port", type=int, default=0, help="co-located worker port for queue telemetry")
    args = parser.parse_args()
    qreader = QueueReader(args.worker_port) if args.worker_port else None

    dest = parse_hostport(args.controller)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    rnd = random.Random("%s-%d" % (args.node, args.seed))
    sampler = CpuSampler(parse_cpus(args.cpus))
    local = None
    if args.local_descriptor:
        from freshbind.causal_features import LocalDescriptor
        local = LocalDescriptor(sample_s=1.0 / args.sample_hz)
    period = 1.0 / args.sample_hz
    latest = [None]                     # (sample_ts, cpu, sample_seq, queue fields or None); replaced atomically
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
                reply.update(sample_ts=cur[0], cpu=cur[1], sample_seq=cur[2], **(cur[3] or {}))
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
                latest[0] = (now, cpu, stats["samples"], qreader.read() if qreader else None)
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
                    msg.update(cur[3] or {})
                    if qreader is not None:
                        msg["q_err"] = qreader.errors
                        qreader.mark_sent()
                    if local is not None:
                        msg["local"] = local.message()
                    if rnd.random() < args.loss:
                        stats["dropped"] += 1
                    else:
                        stats["sent"] += 1
                        data = json.dumps(msg, separators=(",", ":")).encode()
                        stats["bytes_out"] = stats.get("bytes_out", 0) + len(data)
                        with cv:
                            heapq.heappush(pending, (now + args.extra_delay_ms / 1000.0, stats["seq"], data))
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
