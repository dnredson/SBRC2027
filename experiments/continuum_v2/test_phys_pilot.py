"""Offline tests of the physical-pilot analysis on synthetic data (no device is touched)."""
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
import experiments.continuum_v2.phys_pilot as P  # noqa: E402


class PhysPilot(unittest.TestCase):
    def test_plan_deterministic_and_guarded(self):
        a, b = P.make_plan(), P.make_plan()
        self.assertEqual(a["sha256"], b["sha256"])
        self.assertEqual(a["status"], "prepared-not-executed")
        self.assertTrue(all(r["block"] in "CQS" for r in a["runs"]))
        self.assertEqual(len({r["seed"] for r in a["runs"]}), a["n_runs"])

        class A:
            authorized, plan_sha = "", ""
        with self.assertRaises(SystemExit):
            P.execute(A())

    def test_predictability_ar1(self):
        rnd, q, s = random.Random(1), 3.0, []
        for k in range(4000):          # AR(1) with rho 0.9 per 0.25 s around 3
            q = 3 + 0.9 * (q - 3) + rnd.gauss(0, 1)
            s.append((0.25 * k, q))
        p = P.predictability(s)
        self.assertAlmostEqual(p["0.25"]["rho"], 0.9, delta=0.03)
        self.assertAlmostEqual(p["1.0"]["rho"], 0.9 ** 4, delta=0.05)
        self.assertGreater(p["0.25"]["r2_ar1"], p["2.0"]["r2_ar1"])
        self.assertGreaterEqual(p["2.0"]["r2_ar1"], p["2.0"]["r2_persistence"])

    def test_switching(self):
        probes = []
        for k in range(100):           # A best on even probes, B on odd; C never
            probes.append((2.0 * k, dict(A=50 if k % 2 == 0 else 150, B=150 if k % 2 == 0 else 50, C=120)))
        r = P.switching(probes, deadline_ms=1000)
        self.assertEqual(r["O_INST"], 50)
        self.assertEqual(r["CONST"], 100)
        self.assertEqual(r["gain"], 50)
        self.assertEqual(r["mean_run_probes"], 1)
        self.assertEqual(r["stale_winner"]["0.0"], 50)
        self.assertEqual(r["stale_winner"]["2.0"], 150)   # stale by one probe = always wrong here

    def test_contention_slope(self):
        reqs = [dict(rho=0.6, background="off", exec_ms=80, inflight_at_arrival=k % 4, sojourn_ms=80 + 80 * (k % 4))
                for k in range(40)]
        c = P.contention(reqs)["rho0.6-off"]
        self.assertAlmostEqual(c["sojourn_slope_ms_per_job"], 80)
        self.assertAlmostEqual(c["sojourn_intercept_ms"], 80)


if __name__ == "__main__":
    unittest.main()
