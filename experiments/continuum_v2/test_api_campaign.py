"""API characterisation campaign: plan, gating, mock end-to-end with the persistent ledger, resumption,
budget stop, analysis compatibility.  No key, no network.
python3 -m unittest experiments.continuum_v2.test_api_campaign
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

from experiments.continuum_v2 import api_campaign as AC
from freshbind.continuum.ledger import Ledger

ROOT = AC.ROOT
REQUIRED = ["H-cold", "H-warm", "H-free", "H-conc4", "H-think"]


class Plan(unittest.TestCase):
    def test_plan_is_draft_and_deterministic(self):
        a, b = AC.build_plan(), AC.build_plan()
        self.assertEqual(json.dumps(a, sort_keys=True), json.dumps(b, sort_keys=True))
        self.assertEqual(a["status"], "draft")
        self.assertEqual(a["totals"]["calls_required"], 680)
        self.assertGreaterEqual(a["ledger"]["budget_usd"], a["totals"]["bound_usd_required"])
        self.assertFalse(a["confirmatory"])

    def test_prompts_are_the_local_benchmark_prompts(self):
        data, _ = AC.load_snapshots()
        s = data["snapshots"][0]
        for info in AC.S.INFO_LEVELS:
            hints = AC.ST.uncertainty_hints(s) if info == "uncertainty" else None
            self.assertEqual(AC.prompt_for(s, info), AC.S.render(s, info, hints))

    def test_requests_match_cell(self):
        cell = dict(AC.CELLS[1])
        body = AC.backend_for(cell).request("p", "k")[1]
        self.assertEqual(body["thinking"], {"type": "disabled"})
        self.assertEqual(body["output_config"]["format"]["schema"], AC.deciders.SCHEMA)
        self.assertEqual(body["output_config"]["effort"], "low")
        self.assertNotIn("temperature", body)
        sonnet = AC.backend_for([c for c in AC.CELLS if c["cell"] == "S-warm"][0]).request("p", "k")[1]
        self.assertNotIn("thinking", sonnet)                     # 'disabled' would be a 400 on Sonnet 5.6
        self.assertGreaterEqual(sonnet["max_tokens"], 1024)

    def test_live_run_blocked_without_approval(self):
        r = subprocess.run([sys.executable, "experiments/continuum_v2/api_campaign.py", "run", "--session", "S1",
                            "--out", tempfile.mkdtemp()], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn(b"BLOCKED", r.stderr + r.stdout)


class MockRun(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.plan = AC.build_plan()
        self.out = os.path.join(self.tmp.name, "S1")
        self.led = Ledger(os.path.join(self.tmp.name, "ledger.sqlite3"))
        L = self.plan["ledger"]
        self.led.open(L["campaign"], L["budget_usd"], L["max_calls"])

    def lines(self):
        with open(os.path.join(self.out, "calls.jsonl")) as f:
            return [json.loads(l) for l in f]

    def test_end_to_end_resume_and_analysis(self):
        meta = AC.run(self.plan, "S1", REQUIRED, self.out, self.led, mock=True, log=lambda *a: None)
        self.assertIsNone(meta["stop"])
        recs = self.lines()
        self.assertEqual(len(recs), 560)
        self.assertEqual(len({r["key"] for r in recs}), 560)
        self.assertEqual(meta["ledger"]["states"], {"committed": 560})
        self.assertTrue(all(r["label"] for r in recs))
        # resumption: nothing is paid twice
        meta2 = AC.run(self.plan, "S1", REQUIRED, self.out, self.led, mock=True, log=lambda *a: None)
        self.assertEqual(len(self.lines()), 560)
        self.assertEqual(meta2["skipped_done"], 560)
        # analyze_bench reads the API log unchanged
        r = subprocess.run([sys.executable, "experiments/continuum_v2/analyze_bench.py", self.out], cwd=ROOT,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(r.returncode, 0, r.stderr.decode()[-500:])
        a = json.loads(r.stdout)
        m = a["models"]["claude-haiku-5-5"]
        self.assertEqual(m["warm/temporal"]["n"], 120)
        self.assertIn("decomposition", m["warm_free/temporal"])
        self.assertTrue(a["mock"])

    def test_budget_stop_is_persistent(self):
        led = Ledger(os.path.join(self.tmp.name, "small.sqlite3"))
        led.open(self.plan["ledger"]["campaign"], 0.002, 10000)
        meta = AC.run(self.plan, "S1", ["H-warm"], self.out, led, mock=True, log=lambda *a: None)
        self.assertIsNotNone(meta["stop"])
        st = led.status(self.plan["ledger"]["campaign"])
        self.assertEqual(st["stop_reason"], "budget")
        self.assertLessEqual(st["spent_usd"] + st["outstanding_usd"], 0.002 + 1e-12)
        n = len(self.lines())
        AC.run(self.plan, "S1", ["H-warm"], self.out, led, mock=True, log=lambda *a: None)
        self.assertEqual(len(self.lines()), n)                   # stopped campaign: no further calls

    def test_failures_stay_counted(self):
        meta = AC.run(self.plan, "S1", ["H-cold"], self.out, self.led, mock=True, mock_fail_every=1,
                      log=lambda *a: None)
        self.assertEqual(meta["ledger"]["states"], {"unknown": 10})
        self.assertTrue(all(r["timeout"] for r in self.lines()))


if __name__ == "__main__":
    unittest.main()
