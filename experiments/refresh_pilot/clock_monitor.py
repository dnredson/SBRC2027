#!/usr/bin/env python3
"""Clock-offset monitor for the refresh pilot (measurement only; runs beside the campaign on the controller host).

Every --interval seconds it sends a burst of --burst UDP probes to each edge agent's probe endpoint (the same
endpoint the controller uses) and logs, per probe, the four timestamps t1 (local send), t2 (agent receive),
t3 (agent send), t4 (local receive) and the NTP-style estimates
    offset = ((t2 - t1) + (t3 - t4)) / 2      (agent clock minus controller clock)
    rtt    = (t4 - t1) - (t3 - t2)            (network round trip, excluding the agent's hold time)
The analysis takes, per burst, the minimum-rtt probe and interpolates the offset at each decision instant.
Probe ids are tagged "clk:" so they can never be confused with controller probes (the controller only accepts
replies to its own probe ids).  Agents that are not running simply time out (logged, not an error).

Usage: clock_monitor.py --inventory <inventory.json> --out <file.jsonl> [--interval 5] [--burst 3]
Stop with SIGINT/SIGTERM.
"""
import argparse
import json
import signal
import socket
import time


def wall():
    return time.time()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--inventory", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--interval", type=float, default=5.0)
    ap.add_argument("--burst", type=int, default=3)
    ap.add_argument("--gap", type=float, default=0.05, help="seconds between probes of a burst")
    ap.add_argument("--timeout", type=float, default=0.3)
    a = ap.parse_args()
    inv = json.load(open(a.inventory))
    targets = [(n["name"], (n["host"], int(n["probe_port"]))) for n in inv["nodes"]
               if n.get("probe") and n.get("probe_port")]
    stop = [False]

    def _stop(*_):
        stop[0] = True
    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    seq = 0
    with open(a.out, "a") as f:
        while not stop[0]:
            t_burst = wall()
            for name, addr in targets:
                for k in range(a.burst):
                    seq += 1
                    pid = "clk:%d" % seq
                    t1 = wall()
                    s.sendto(json.dumps(dict(probe_id=pid, node=name)).encode(), addr)
                    rec = dict(node=name, probe_id=pid, burst_t=t_burst, t1=t1, ok=False)
                    deadline = t1 + a.timeout
                    while True:
                        left = deadline - wall()
                        if left <= 0:
                            break
                        s.settimeout(left)
                        try:
                            data, _ = s.recvfrom(4096)
                        except socket.timeout:
                            break
                        t4 = wall()
                        try:
                            r = json.loads(data.decode())
                        except ValueError:
                            continue
                        if r.get("probe_id") != pid:
                            continue          # stale reply of an earlier (timed-out) probe
                        t2, t3 = r.get("t_agent_recv"), r.get("t_agent_send")
                        if t2 is None or t3 is None:
                            break
                        rec.update(ok=True, t2=t2, t3=t3, t4=t4,
                                   offset_ms=((t2 - t1) + (t3 - t4)) / 2 * 1000.0,
                                   rtt_ms=((t4 - t1) - (t3 - t2)) * 1000.0,
                                   hold_ms=(t3 - t2) * 1000.0)
                        break
                    f.write(json.dumps(rec, separators=(",", ":")) + "\n")
                    time.sleep(a.gap)
            f.flush()
            while not stop[0] and wall() < t_burst + a.interval:
                time.sleep(0.1)
    s.close()


if __name__ == "__main__":
    main()
