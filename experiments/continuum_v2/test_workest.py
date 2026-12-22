"""Remaining-work telemetry: estimator correctness, causality (no temporal leakage), slots, live worker gate.
python3 -m unittest experiments.continuum_v2.test_workest   (loopback only; no device, GPU or network)
"""
import heapq
import json
import os
import random
import socket
import subprocess
import sys
import threading
import time
import unittest

from freshbind.continuum.workest import QueueDetail, ServiceModel, estimate
from freshbind.testbed.agent import QueueReader
from freshbind.testbed.common import send_request

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def fifo_trace(jobs, slots):
    """jobs: [(arrival_s, size_s, klass)] -> events [(t, order, kind, rid, extra)] of a FIFO c-slot server."""
    free = [0.0] * slots
    ev = []
    for rid, (a, size, k) in enumerate(sorted(jobs, key=lambda j: j[0])):
        s = max(a, heapq.heappop(free))
        f = s + size
        heapq.heappush(free, f)
        ev += [(a, 1, "admit", rid, k), (s, 2, "start", rid, None), (f, 0, "finish", rid, size * 1e3)]
    return sorted(ev, key=lambda e: (e[0], e[1], e[3]))


def snapshots(jobs, slots, times, window=50):
    """Replays the trace into a QueueDetail and snapshots it at `times` (events at t <= time applied first)."""
    det = QueueDetail(slots, ServiceModel(window), clock=lambda: 0.0)
    ev, out, k = fifo_trace(jobs, slots), [], 0
    for t in times:
        while k < len(ev) and ev[k][0] <= t:
            tt, _, kind, rid, x = ev[k]
            if kind == "admit":
                det.admit(rid, x, tt)
            elif kind == "start":
                det.start(rid, tt)
            else:
                det.finish(rid, x, tt)
            k += 1
        s = det.snapshot(t)
        s.pop("est_us")
        out.append(s)
    return out


def workload(seed, n=None, rate=8.0):
    r, t, jobs = random.Random(seed), 0.0, []
    n = n or int(24 * rate)
    for _ in range(n):
        t += r.expovariate(rate)
        k = "low" if r.random() < 0.5 else "medium"
        jobs.append((t, (0.02 if k == "low" else 0.09) * r.uniform(0.8, 1.2), k))
    return jobs


class Estimator(unittest.TestCase):
    def test_conditional_residual(self):
        m = ServiceModel()
        for v in (10, 20, 30, 100):
            m.add("a", v)
        self.assertEqual(m.residual("a", 0), (40.0, "conditional"))
        self.assertEqual(m.residual("a", 25), (65.0 - 25, "conditional"))    # E[S | S > 25] = 65
        self.assertEqual(m.residual("a", 150), (0.0, "tail_unseen"))
        self.assertEqual(m.residual("b", 5)[1], "mean_pooled")
        self.assertEqual(m.mean("zzz")[1], "pooled")
        self.assertEqual(ServiceModel().residual("x", 1.0), (0.0, "unknown"))

    def test_window_eviction(self):
        m = ServiceModel(window=3)
        for v in (1, 2, 3, 100):
            m.add("a", v)
        self.assertEqual(m.n("a"), 3)
        self.assertEqual(m.mean("a")[0], 35.0)
        self.assertEqual(m.sorted["a"], [2, 3, 100])

    def test_single_slot_sum_and_next_wait(self):
        m = ServiceModel()
        for v in (50, 50):
            m.add("med", v)
        m.add("low", 10)
        e = estimate(["low", "med"], [("med", 20.0)], 1, m)
        self.assertAlmostEqual(e["work_ms"], 30 + 10 + 50)
        self.assertAlmostEqual(e["wait_next_ms"], e["work_ms"])
        self.assertAlmostEqual(e["work_naive_ms"], 90)

    def test_multi_slot_first_availability(self):
        m = ServiceModel()
        m.add("a", 100)
        # 2 slots: running residuals 80 and 30; waiting a(100), a(100): slot1 30->130, slot2 80->180 -> next at 130
        e = estimate(["a", "a"], [("a", 20.0), ("a", 70.0)], 2, m)
        self.assertAlmostEqual(e["work_ms"], 80 + 30 + 200)
        self.assertAlmostEqual(e["wait_next_ms"], 130)
        # idle slot: new arrival does not wait
        self.assertEqual(estimate([], [("a", 20.0)], 2, m)["wait_next_ms"], 0.0)

    def test_counts_and_classes(self):
        s = snapshots(workload(1), 1, [10.0])[0]
        self.assertEqual(s["n_run"] + s["n_wait"], sum(s["classes"].values()))
        self.assertLessEqual(s["n_run"], 1)


class NoLeak(unittest.TestCase):
    """Changing anything that happens after t (sizes of jobs still unfinished at t) must not change the
    snapshot at t.  The test also checks it can detect a change (later snapshots differ)."""

    def check(self, slots):
        jobs = workload(7 + slots, rate=8.0 * slots)
        times = [2.0 + 0.25 * k for k in range(80)]
        base = snapshots(jobs, slots, times)
        trace = fifo_trace(jobs, slots)
        fin = {rid: t for t, _, kind, rid, _ in trace if kind == "finish"}
        for cut in (5.0, 9.0, 15.0):
            alt = [(a, size * (3.0 if fin[i] > cut else 1.0), k) for i, (a, size, k) in
                   enumerate(sorted(jobs, key=lambda j: j[0]))]
            other = snapshots(alt, slots, times)
            for t, x, y in zip(times, base, other):
                if t <= cut:
                    self.assertEqual(x, y, "leak at t=%s cut=%s slots=%d" % (t, cut, slots))
            self.assertTrue(any(x != y for t, x, y in zip(times, base, other) if t > cut))

    def test_single_slot(self):
        self.check(1)

    def test_two_slots(self):
        self.check(2)

    def test_four_slots(self):
        self.check(4)


class LiveWorker(unittest.TestCase):
    """Real worker subprocess with --queue-detail: observed waiting/running, class table, model at completion."""

    def run_worker(self, slots):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        p = subprocess.Popen([sys.executable, "-m", "freshbind.testbed.worker", "--node", "w", "--bind", "127.0.0.1",
                              "--port", str(port), "--slots", str(slots), "--queue-detail"], cwd=ROOT,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, universal_newlines=True)
        self.assertIn("listening", p.stdout.readline())
        return p, port

    def test_gate_single_and_two_slots(self):
        for slots in (1, 2):
            p, port = self.run_worker(slots)
            try:
                replies = []

                def one(i):
                    replies.append(send_request("127.0.0.1", port, dict(task="synthetic", params=dict(
                        iterations=12000000), klass="syn", req_id="r%d" % i)))
                th = [threading.Thread(target=one, args=(i,)) for i in range(4)]
                for t in th:
                    t.start()
                    time.sleep(0.02)
                time.sleep(0.1)
                q = send_request("127.0.0.1", port, dict(task="queue"))["queue"]
                d = q["detail"]
                self.assertEqual(d["n_run"], min(4, slots))
                self.assertEqual(d["n_wait"], 4 - min(4, slots))
                self.assertEqual(d["classes"], {"syn": 4})
                self.assertEqual((q["running"], q["waiting"]), (d["n_run"], d["n_wait"]))
                self.assertEqual(d["n_run"] + d["n_wait"] + d["n_end"], q["n"])          # exact invariant
                self.assertEqual(d["rules"].get("unknown", 0) + d["rules"].get("wait_unknown", 0), 4)  # no sample yet
                for t in th:
                    t.join(60)
                self.assertTrue(all(r["ok"] and r["ahead_at_arrival"] == r["inflight_at_arrival"] - 1 for r in replies))
                starts = sorted(r["t_exec_start"] for r in replies)
                q2 = send_request("127.0.0.1", port, dict(task="queue"))["queue"]
                self.assertEqual((q2["detail"]["n_run"], q2["detail"]["n_wait"]), (0, 0))
                self.assertEqual(q2["detail"]["work_ms"], 0.0)
                # model learned only after completion: a new waiting request now gets a class mean
                rd = QueueReader(port).read()
                self.assertIn("q_work_ms", rd)
                self.assertGreater(starts[-1], starts[0])
            finally:
                p.terminate()
                p.wait(10)

    def test_invariant_under_load_and_cleanup(self):
        """Many concurrent short jobs; every read must satisfy n_run <= slots and n_run + n_wait + n_end = n;
        the worker's private tmpfs record directory disappears on SIGTERM."""
        info_dirs = set(os.listdir("/dev/shm")) if os.path.isdir("/dev/shm") else set()
        p, port = self.run_worker(2)
        try:
            stop = [False]

            def load():
                i = 0
                while not stop[0]:
                    threading.Thread(target=send_request, args=("127.0.0.1", port, dict(
                        task="synthetic", params=dict(iterations=200000), klass="s"))).start()
                    i += 1
                    time.sleep(0.004)
            th = threading.Thread(target=load)
            th.start()
            reads = []
            for _ in range(150):
                reads.append(send_request("127.0.0.1", port, dict(task="queue"))["queue"])
                time.sleep(0.01)
            stop[0] = True
            th.join()
            for q in reads:
                d = q["detail"]
                self.assertLessEqual(d["n_run"], 2)
                self.assertEqual(d["n_run"] + d["n_wait"] + d["n_end"], q["n"])
            self.assertTrue(any(q["detail"]["n_run"] == 2 for q in reads))
            self.assertTrue(any(q["detail"]["n_wait"] > 0 for q in reads))
            time.sleep(1.0)
            mine = [x for x in os.listdir("/dev/shm") if x.startswith("freshbind-track-")] \
                if os.path.isdir("/dev/shm") else []
            self.assertTrue(mine)
        finally:
            p.terminate()
            p.wait(10)
        new = [x for x in mine if x not in info_dirs]
        self.assertTrue(new)
        self.assertFalse([x for x in new if os.path.exists(os.path.join("/dev/shm", x))])   # removed on SIGTERM

    def test_default_worker_unchanged(self):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        p = subprocess.Popen([sys.executable, "-m", "freshbind.testbed.worker", "--node", "w", "--bind", "127.0.0.1",
                              "--port", str(port), "--slots", "1"], cwd=ROOT,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, universal_newlines=True)
        try:
            self.assertIn("listening", p.stdout.readline())
            q = send_request("127.0.0.1", port, dict(task="queue"))["queue"]
            self.assertNotIn("detail", q)
            self.assertNotIn("q_work_ms", QueueReader(port).read())
        finally:
            p.terminate()
            p.wait(10)


if __name__ == "__main__":
    unittest.main()
