"""Queue telemetry (worker -> agent -> controller -> policies/prompt).  Loopback only, no GPU, no network.
python3 -m unittest experiments.continuum_v2.test_queue_telemetry
"""
import json
import os
import socket
import subprocess
import sys
import threading
import time
import unittest
from concurrent.futures import ProcessPoolExecutor

from freshbind.continuum import snapshot as S, strategies as ST
from freshbind.continuum import live
from freshbind.testbed import worker as W
from freshbind.testbed.agent import QueueReader
from freshbind.testbed.common import send_request
from freshbind.testbed.controller import State
from freshbind.testbed.policies import POLICIES, NodeView

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


class Counters(unittest.TestCase):
    def test_integral_peak_and_window(self):
        q = W.QueueStats(slots=1)
        q.arrive(); q.arrive(); q.arrive()
        time.sleep(0.05)
        r = q.read()
        self.assertEqual((r["n"], r["running"], r["waiting"], r["peak"]), (3, 1, 2, 3))
        self.assertGreater(r["area"], 3 * 0.04)
        q.depart(10.0); q.depart(30.0); q.depart(None)
        r2 = q.read()
        self.assertEqual((r2["n"], r2["arrivals"], r2["completions"], r2["svc_n"]), (0, 3, 3, 2))
        self.assertEqual(r2["peak"], 3)            # peak since the previous read, then reset
        self.assertEqual(q.read()["peak"], 0)
        self.assertAlmostEqual(r2["svc_ewma_ms"], 0.2 * 30 + 0.8 * 10)

    def test_reader_window_mean(self):
        seq = iter([dict(n=2, waiting=1, slots=1, peak=2, arrivals=2, completions=0, area=0.0, mono=10.0),
                    dict(n=0, waiting=0, slots=1, peak=4, arrivals=4, completions=4, area=3.0, mono=11.0),
                    dict(n=1, waiting=0, slots=1, peak=1, arrivals=5, completions=4, area=4.0, mono=12.0)])
        r = QueueReader(1, request=lambda: dict(queue=next(seq)))
        a = r.read()
        r.mark_sent()
        b = r.read()
        c = r.read()
        self.assertEqual(a["q_mean"], 2.0)          # first read: instantaneous
        self.assertEqual((b["q_mean"], b["q_peak"]), (3.0, 4))
        self.assertEqual((c["q_mean"], c["q_peak"]), (2.0, 4))   # window since mark_sent: 4 req-s / 2 s

    def test_reader_failure_is_absent_not_zero(self):
        def boom():
            raise ConnectionRefusedError()
        r = QueueReader(1, request=boom)
        self.assertIsNone(r.read())
        self.assertEqual(r.errors, 1)


def _free_port(kind=socket.SOCK_STREAM):
    s = socket.socket(socket.AF_INET, kind)
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class LoopbackPipeline(unittest.TestCase):
    """Real worker (subprocess) + real agent (subprocess) + UDP socket standing in for the controller."""

    def test_end_to_end(self):
        wport = _free_port()
        udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        udp.bind(("127.0.0.1", 0))
        udp.settimeout(5)
        env = dict(os.environ, PYTHONPATH=ROOT)
        worker = subprocess.Popen([sys.executable, "-m", "freshbind.testbed.worker", "--node", "w", "--bind",
                                   "127.0.0.1", "--port", str(wport), "--slots", "1"], env=env,
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.addCleanup(worker.stdout.close)
        self.addCleanup(worker.wait)
        self.addCleanup(worker.kill)
        self.assertIn(b"listening", worker.stdout.readline())
        agent = subprocess.Popen([sys.executable, "-m", "freshbind.testbed.agent", "--node", "w", "--controller",
                                  "127.0.0.1:%d" % udp.getsockname()[1], "--interval", "0.5", "--sample-hz", "20",
                                  "--worker-port", str(wport), "--duration", "4"], env=env,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(agent.wait)
        self.addCleanup(agent.kill)
        self.addCleanup(udp.close)
        # a burst of 6 CPU-bound requests on a 1-slot worker: queue builds up, then drains
        threads = [threading.Thread(target=send_request, args=("127.0.0.1", wport, dict(
            task="synthetic", params=dict(iterations=300000), req_id=i))) for i in range(6)]
        for t in threads:
            t.start()
        msgs = []
        t_end = time.time() + 4.5
        while time.time() < t_end:
            try:
                msgs.append(json.loads(udp.recv(65536).decode()))
            except socket.timeout:
                break
        for t in threads:
            t.join()
        q = [m for m in msgs if "q_n" in m]
        self.assertTrue(q, "no queue fields in telemetry")
        self.assertGreaterEqual(max(m["q_peak"] for m in q), 2)
        self.assertEqual(max(m["q_arr"] for m in q), 6)
        self.assertTrue(all(m["q_err"] == 0 and m["q_slots"] == 1 for m in q))
        self.assertTrue(any(m["q_wait"] >= 1 for m in q) or max(m["q_peak"] for m in q) >= 2)


def _views_from(snap, rtt_override=None):
    """NodeViews carrying exactly the information of a synthetic snapshot (except `hidden`)."""
    now = 1000.0
    views = []
    for s in snap["sites"]:
        v = NodeView(s["site"], slots=s["slots"], rtt_ms=s["rtt_ms"])
        v.last_cpu, v.queue, v.interval = s["last_cpu"], s["queue"], s["interval_s"]
        v.sample_ts = v.queue_ts = now - s["age_s"]
        v.hist8, v.hist_queue = list(s["hist_cpu"]), list(s["hist_queue"])
        v.hist_queue_t = [now - a for a in s["hist_age_s"]]
        v.qtel = dict(q_svc_ms=s["svc_idle_ms"][snap["klass"]], q_slots=s["slots"])
        views.append((s["label"], v))
    views.sort(key=lambda x: x[0])
    return now, [v for _, v in views]


class Parity(unittest.TestCase):
    """live_snapshot on NodeViews reproduces the synthetic snapshot: same choices, same prompt text."""

    def test_strategies_and_prompt_match(self):
        snaps = S.generate(30, seed=4242)["snapshots"]
        for snap in snaps:
            now, views = _views_from(snap)
            req = dict(klass=snap["klass"], deadline_ms=snap["deadline_ms"])
            ls = live.live_snapshot(views, now, req, load_k=0.0)
            for s, t in zip(ls["sites"], snap["sites"]):
                s["load_k"] = t["load_k"]          # synthetic CPU-inflation term, live default is 0
            for name, fn in live.CV2_STRATEGIES.items():
                self.assertEqual(fn(ls)[0], fn(snap)[0], (snap["id"], name))
            for info in S.INFO_LEVELS:
                hints = ST.uncertainty_hints(snap) if info == "uncertainty" else None
                self.assertEqual(S.render(ls, info, hints), S.render(snap, info, hints))

    def test_cv2_policy_and_fallback(self):
        snap = S.generate(3, seed=7)["snapshots"][0]
        now, views = _views_from(snap)
        pol = POLICIES["cv2_pred_unc"]()
        node, detail = pol.select(views, now, request=dict(klass=snap["klass"], deadline_ms=snap["deadline_ms"]))
        self.assertFalse(detail["_cv2"]["fallback_used"])
        views[0].queue = None
        node, detail = pol.select(views, now, request=dict(klass=snap["klass"]))
        self.assertTrue(detail["_cv2"]["fallback_used"])

    def test_llm_snapshot_prompt_uses_render(self):
        snap = S.generate(3, seed=7)["snapshots"][0]
        now, views = _views_from(snap)
        seen = []

        class Rec(object):
            def describe(self):
                return {}

            def decide(self, prompt):
                seen.append(prompt)
                return dict(label="B", reason="ok", wall_ms=1.0)
        pol = live.LLMv2(backend=dict(kind="ollama", model="x"), prompt_format="snapshot", llm_info="temporal")
        pol.backend = Rec()
        node, d = pol.select(views, now, request=dict(klass=snap["klass"], deadline_ms=snap["deadline_ms"]))
        self.assertIn("reported queue", seen[0])
        self.assertIn("Each site runs one request at a time", seen[0])
        self.assertFalse(d["_decider"]["fallback_used"])


class ControllerStore(unittest.TestCase):
    def test_push_fields(self):
        st = State([dict(name="a", host="h", port=1)], 0.3)
        st.telemetry(dict(node="a", seq=1, cpu=40.0, sample_ts=10.0, q_n=3, q_ts=10.01, q_wait=2, q_slots=1,
                          q_mean=2.5, q_peak=4, q_svc_ms=12.0), 10.1)
        st.telemetry(dict(node="a", seq=2, cpu=20.0, sample_ts=15.0), 15.1)     # old agent: no queue fields
        n = st.by_name["a"]
        self.assertEqual((n.queue, n.queue_ts, n.hist_queue), (3, 10.01, [3]))
        self.assertEqual(n.qtel["q_peak"], 4)
        self.assertEqual(n.last_cpu, 20.0)


if __name__ == "__main__":
    unittest.main()
