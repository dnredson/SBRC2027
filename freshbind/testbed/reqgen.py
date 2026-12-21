"""Open-loop request generator.

The arrival trace (Poisson inter-arrivals + demand class + task seed) is a pure
function of (--rate, --duration, --demand, --seed); `--emit-trace` prints it.
Identical traces are therefore replayed across strategies being compared.
Requests are fired at their scheduled instants regardless of completions
(open loop), each on its own thread/connection.
"""
import argparse
import json
import os
import random
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from freshbind.testbed.apps import DEMANDS  # noqa: E402
from freshbind.testbed.common import JsonlLog, mono, parse_hostport, send_request, wall  # noqa: E402


def make_trace(rate, duration, demand, seed, demands=None, deadlines=None, arrivals="poisson"):
    """arrivals: 'poisson' (default, unchanged) or 'periodic' (one request every 1/rate s, first at 1/rate)."""
    demands = demands or DEMANDS
    rnd = random.Random("reqgen-%s-%s-%s-%s" % (rate, duration, demand, seed))
    t, out, i = 0.0, [], 0
    mix = demand.split("+")
    if arrivals not in ("poisson", "periodic"):
        raise ValueError(arrivals)
    while True:
        t = (i + 1) / float(rate) if arrivals == "periodic" else t + rnd.expovariate(rate)
        if t >= duration:
            return out
        d = rnd.choice(mix)
        task, params = demands[d]
        p = dict(params)
        p["seed"] = rnd.randrange(1 << 30)
        item = dict(req_id="r%06d" % i, offset_s=round(t, 6), demand=d, task=task, params=p)
        if deadlines and d in deadlines:
            item["deadline_ms"] = float(deadlines[d])
        out.append(item)
        i += 1


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--controller", default="127.0.0.1:7000")
    parser.add_argument("--rate", type=float, required=True, help="requests/s")
    parser.add_argument("--duration", type=float, required=True)
    parser.add_argument("--demand", default="medium", help="low|medium|high or mix e.g. low+high")
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--start-at", type=float, default=0.0)
    parser.add_argument("--log", default="")
    parser.add_argument("--emit-trace", action="store_true")
    parser.add_argument("--demands-json", default="", help="override DEMANDS after calibration")
    parser.add_argument("--deadlines-json", default="", help='per demand class deadline in ms, e.g. {"low": 250}')
    parser.add_argument("--arrivals", choices=("poisson", "periodic"), default="poisson")
    args = parser.parse_args()
    demands = json.load(open(args.demands_json)) if args.demands_json else None
    deadlines = json.load(open(args.deadlines_json)) if args.deadlines_json else None
    trace = make_trace(args.rate, args.duration, args.demand, args.seed, demands, deadlines, args.arrivals)
    if args.emit_trace:
        print(json.dumps(trace))
        return
    host, port = parse_hostport(args.controller)
    log = JsonlLog(args.log, flush_every=20) if args.log else None
    t0 = args.start_at or wall() + 0.5
    threads = []

    def fire(item):
        rec = dict(item, t_gen=wall())
        m0 = mono()
        try:
            reply = send_request(host, port, dict(item, t_gen=rec["t_gen"]), timeout=600)
            rec.update(t_reply=wall(), ok=bool(reply and reply.get("ok")), node=reply and reply.get("node"))
        except Exception as exc:
            rec.update(t_reply=wall(), ok=False, error=repr(exc))
        rec["e2e_mono_ms"] = (mono() - m0) * 1000.0
        if log:
            log.write(rec)

    for item in trace:
        delay = t0 + item["offset_s"] - wall()
        if delay > 0:
            time.sleep(delay)
        th = threading.Thread(target=fire, args=(item,), daemon=True)
        th.start()
        threads.append(th)
    for th in threads:
        th.join()
    if log:
        log.close()
    print(json.dumps(dict(reqgen="done", n=len(trace))), flush=True)


if __name__ == "__main__":
    main()
