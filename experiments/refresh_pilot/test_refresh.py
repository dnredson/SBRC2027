#!/usr/bin/env python3
"""Unit + loopback tests for the selective-refresh channel (freshbind/testbed/refresh.py, agent probe endpoint)."""
import json
import os
import socket
import subprocess
import sys
import time
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
from freshbind.testbed.policies import NodeView, POLICIES  # noqa: E402
from freshbind.testbed.refresh import Refresh  # noqa: E402
from freshbind.testbed.reqgen import make_trace  # noqa: E402


class Log(object):
    def __init__(self):
        self.rows = []

    def write(self, r):
        self.rows.append(r)


def edges():
    a, b, c = NodeView("ros"), NodeView("jetson"), NodeView("cloud")
    a.probe_addr, b.probe_addr = ("127.0.0.1", 1), ("127.0.0.1", 2)
    return [a, b, c]


class Store(unittest.TestCase):
    def test_newer_only_and_uses_logged(self):
        log = Log()
        r = Refresh("periodic_reuse", obs_log=log)
        n = NodeView("ros")
        self.assertTrue(r.store(n, 50, 10.0, 1, "push", 10.1, 10.1))
        n.obs_uses = 3
        self.assertFalse(r.store(n, 60, 10.0, 1, "probe", 11.0, 11.0))      # same measurement: no replace
        self.assertFalse(r.store(n, 60, 9.0, 0, "probe", 11.0, 11.0))       # older: never regress
        self.assertEqual((n.last_cpu, n.obs_source), (50.0, "push"))
        self.assertTrue(r.store(n, 70, 12.0, 9, "probe", 12.1, 12.1))
        self.assertEqual((n.last_cpu, n.obs_source, n.obs_uses), (70.0, "probe", 0))
        self.assertEqual(log.rows[-1]["uses"], 3)
        self.assertEqual(log.rows[-1]["replaced_by"], "probe")


class Calendar(unittest.TestCase):
    def test_periodic_same_calendar_both_arms(self):
        for mode in ("periodic_discard", "periodic_reuse"):
            r = Refresh(mode, every=4)
            asks = [r.on_arrival(edges(), 0.0)[1] for _ in range(12)]
            self.assertEqual([i + 1 for i, a in enumerate(asks) if a], [4, 8, 12])

    def test_none_never_probes(self):
        r = Refresh("none")
        self.assertFalse(any(r.on_arrival(edges(), 0.0)[1] for _ in range(20)))

    def test_age_bucket_cap(self):
        r = Refresh("age", every=4, age_frac=0.5, interval_s=30)
        ns = edges()
        for n in ns:
            n.sample_ts = 0.0
        asks = [r.on_arrival(ns, 100.0)[1] for _ in range(40)]          # always due (age 100 >= 15)
        self.assertEqual(sum(asks), 10)                                  # at most 1 per 4 arrivals
        self.assertFalse(asks[0])                                        # bucket starts empty
        r2 = Refresh("age", every=4, age_frac=0.5, interval_s=30)
        self.assertFalse(any(r2.on_arrival(ns, 10.0)[1] for _ in range(40)))   # never due (age 10 < 15)

    def test_policy_v2_registered(self):
        self.assertTrue(POLICIES["last_value_v2"].cost_v2)

    def test_periodic_arrivals(self):
        tr = make_trace(1.0, 10, "low", 5, arrivals="periodic")
        self.assertEqual([x["offset_s"] for x in tr], [1.0 * k for k in range(1, 10)])
        self.assertEqual(make_trace(2.0, 3, "low", 5), make_trace(2.0, 3, "low", 5, arrivals="poisson"))


class Loopback(unittest.TestCase):
    """Real agent process with the probe endpoint; controller-side Refresh.probe."""

    @classmethod
    def setUpClass(cls):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.bind(("127.0.0.1", 0))
        cls.sink_port = s.getsockname()[1]
        cls.sink = s
        cls.ports = []
        cls.procs = []
        for delay in (0.0, 20.0):
            p = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            p.bind(("127.0.0.1", 0))
            port = p.getsockname()[1]
            p.close()
            cls.ports.append(port)
            cls.procs.append(subprocess.Popen(
                [sys.executable, os.path.join(ROOT, "freshbind/testbed/agent.py"), "--node", "n%d" % len(cls.procs),
                 "--controller", "127.0.0.1:%d" % cls.sink_port, "--interval", "30", "--duration", "15",
                 "--probe-port", str(port), "--probe-delay-ms", str(delay)],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT))
        time.sleep(1.5)

    @classmethod
    def tearDownClass(cls):
        for p in cls.procs:
            p.terminate()
            p.wait(5)
        cls.sink.close()

    def test_probe_roundtrip_delay_and_monotone_seq(self):
        r = Refresh("periodic_reuse", timeout_ms=200)
        targets = [("n0", ("127.0.0.1", self.ports[0])), ("n1", ("127.0.0.1", self.ports[1]))]
        a = r.probe(targets, "t1")
        time.sleep(0.6)
        b = r.probe(targets, "t2")
        for res in (a, b):
            self.assertTrue(all(res[k]["ok"] for k in ("n0", "n1")), res)
            self.assertGreaterEqual(res["n1"]["rtt_ms"], 19.0)
            self.assertLess(res["n0"]["rtt_ms"], 15.0)
            for k in ("n0", "n1"):
                self.assertLessEqual(res[k]["sample_ts"], res[k]["t_recv"])            # no future samples
                self.assertGreater(res[k]["bytes_up"], 0)
                self.assertGreater(res[k]["bytes_down"], 0)
        self.assertGreater(b["n0"]["sample_seq"], a["n0"]["sample_seq"])

    def test_timeout_fallback(self):
        r = Refresh("periodic_reuse", timeout_ms=5)
        res = r.probe([("n1", ("127.0.0.1", self.ports[1]))], "t3")                 # 20 ms delay > 5 ms timeout
        self.assertFalse(res["n1"]["ok"])
        self.assertTrue(res["n1"].get("timeout"))
        time.sleep(0.05)
        res2 = Refresh("periodic_reuse", timeout_ms=200).probe([("n1", ("127.0.0.1", self.ports[1]))], "t4")
        self.assertTrue(res2["n1"]["ok"])                                           # late t3 reply never used


class TestClockCorrection(unittest.TestCase):
    def test_interpolation_and_gaps(self):
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from analyze import Clock
        c = Clock({"n": [(100.0, 0.002, 1.0), (110.0, 0.004, 1.0)]})
        self.assertAlmostEqual(c.offset("n", 105.0), 0.003)
        self.assertEqual(c.offset("cloud", 105.0), 0.0)              # never monitored: controller host
        self.assertAlmostEqual(c.offset("n", 125.0), 0.004)           # within MAX_GAP_S of last estimate
        self.assertIsNone(c.offset("n", 200.0))                        # too far: no correction invented


if __name__ == "__main__":
    unittest.main()
