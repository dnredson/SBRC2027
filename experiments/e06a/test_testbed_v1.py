"""Testbed integration tests for the v1 uncertainty-aware policies and the LLM decider."""
import copy
import http.server
import json
import sys
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from freshbind.testbed.policies import POLICIES, NodeView  # noqa: E402
from freshbind.causal_features import LocalDescriptor  # noqa: E402

V1 = str(ROOT / "models" / "freshbind-v1")


def make_node(name, last, volatile, age_ref=100.0):
    n = NodeView(name, 1.0, 4, 2.0, 12.5)
    ld = LocalDescriptor()
    import random
    rnd = random.Random(name)
    for i in range(480):
        u = last + (rnd.uniform(-25, 25) if volatile else rnd.uniform(-0.5, 0.5))
        ld.update(i * 0.25, max(0.0, min(100.0, u)))
    n.last_cpu, n.sample_ts, n.interval, n.local = last, age_ref, 15.0, ld.message()
    n.hist8 = [last + (rnd.uniform(-25, 25) if volatile else 0.0) for _ in range(7)] + [last]
    n.hist8_t = [age_ref - 15 * (7 - i) for i in range(8)]
    n.history, n.ewma = n.hist8[-4:], last
    return n


class V1PolicyTest(unittest.TestCase):
    def test_uncertainty_prefers_calm_node_at_equal_last_value(self):
        calm, wild = make_node("calm", 60.0, False), make_node("wild", 58.0, True)
        req = dict(params=dict(points=1300))
        lv = POLICIES["last_value"](seed=0).select([calm, wild], 110.0, request=req)[0].name
        self.assertEqual(lv, "wild")                      # last value ignores volatility
        for name in ("unc_te_a", "unc_te_b", "unc_gb_rel", "cpu_unc_te_b"):
            node, detail = POLICIES[name](seed=0, v1_dir=V1).select([calm, wild], 110.0, request=req)
            self.assertEqual(node.name, "calm", name)
            self.assertGreater(detail["wild"]["r"], detail["calm"]["r"], name)

    def test_all_v1_policies_run_and_snapshot_copy(self):
        nodes = [make_node("a", 30.0, False), make_node("b", 70.0, True)]
        snap = [copy.copy(n) for n in nodes]
        self.assertEqual(snap[0].hist8, nodes[0].hist8)
        for name in ("unc_age", "unc_te_a", "unc_te_b", "unc_gb_rel", "cpu_gb", "cpu_unc_te_b"):
            node, detail = POLICIES[name](seed=0, v1_dir=V1).select(snap, 110.0)
            self.assertIn(node.name, ("a", "b"))
            self.assertEqual(set(detail), {"a", "b"})


class _FakeOllama(http.server.BaseHTTPRequestHandler):
    answer = '{"node": "calm"}'
    delay = 0.0

    def do_POST(self):
        import time
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert body["format"] == "json" and body["stream"] is False
        time.sleep(self.delay)
        out = json.dumps(dict(response=self.answer, total_duration=2e6, load_duration=1e5, prompt_eval_duration=1e6,
                              eval_duration=8e5, prompt_eval_count=120, eval_count=6)).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *a):
        pass


class LLMDeciderTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = http.server.HTTPServer(("127.0.0.1", 0), _FakeOllama)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = "http://127.0.0.1:%d" % cls.srv.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def decide(self, answer, delay=0.0, timeout=5.0):
        _FakeOllama.answer, _FakeOllama.delay = answer, delay
        p = POLICIES["llm"](seed=0, v1_dir=V1, llm_url=self.url, llm_timeout=timeout)
        nodes = [make_node("calm", 60.0, False), make_node("wild", 58.0, True)]
        return p.select(nodes, 110.0, request=dict(params=dict(points=1300)))

    def test_valid_answer_and_timing(self):
        node, detail = self.decide('{"node": "wild"}')
        info = detail["_decider"]
        self.assertEqual(node.name, "wild")
        self.assertFalse(info["fallback_used"])
        self.assertAlmostEqual(info["total_ms"], 2.0)
        self.assertEqual(info["eval_tokens"], 6)

    def test_invalid_answer_uses_fallback(self):
        node, detail = self.decide('{"node": "nonexistent"}')
        self.assertTrue(detail["_decider"]["fallback_used"])
        self.assertEqual(node.name, "calm")          # fallback cpu_unc_te_b prefers the calm node

    def test_timeout_uses_fallback(self):
        node, detail = self.decide('{"node": "wild"}', delay=1.5, timeout=0.5)
        self.assertTrue(detail["_decider"]["fallback_used"])


if __name__ == "__main__":
    unittest.main()
