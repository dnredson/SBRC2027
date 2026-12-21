"""Checks for the exploratory refresh screen. Run directly with python3."""
from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import refresh_screen as rs


class TestRefresh(unittest.TestCase):
    def setUp(self):
        gen = np.random.default_rng(771)
        self.cpu = gen.uniform(0, 100, (3, 40, 1200))
        self.curve = rs.curves(self.cpu)

    def test_descriptor(self):
        for end in (479, 603, 1199):
            w = self.cpu[1, 0, end-479:end+1]
            for j, k in enumerate(rs.LAGS):
                self.assertAlmostEqual(self.curve[1, 0, end-479, j],
                                       np.rint(2*np.abs(w[k:]-w[:-k]).mean())/2)

    def test_future_invariance(self):
        base = rs.inputs(self.cpu, self.curve, 1, 30)
        self.cpu[..., 701:] = 0
        new = rs.inputs(self.cpu, rs.curves(self.cpu), 1, 30)
        for a, b in zip(base, new):
            np.testing.assert_equal(a.reshape(40, 600, 3)[:, :101],
                                    b.reshape(40, 600, 3)[:, :101])

    def test_static_and_quota(self):
        self.cpu.fill(50)
        curve = rs.curves(self.cpu)
        def run(m):
            return rs.stream(self.cpu, curve, 1, 30, 1300, False, 6.1, m)
        lv = run("lv")
        self.assertEqual(run("te_b")["probe_pairs"], 0)
        self.assertAlmostEqual(run("every")["mean_ms"] - lv["mean_ms"], 6.1)
        self.assertEqual(run("periodic")["probe_pairs"], 40 * (150 // 4))
        self.assertAlmostEqual(lv["mean_ms"], lv["oracle_ms"])
        self.assertEqual(run("periodic"), dict(run("periodic_no_reuse"), mode="periodic"))

    def test_ranking(self):
        rows = list(rs.screen(self.cpu, self.curve, 3, 30, 1300))
        for q in (.10, .25):
            sub = [r for r in rows if r["quota"] == q and r["probe_ms"] == 6.1]
            self.assertTrue(all(r["probe_pairs"] == q*r["states"] for r in sub))
            bound = next(r for r in sub if r["score"] == "privileged")
            self.assertAlmostEqual(bound["net_saved_ms"], max(r["net_saved_ms"] for r in sub))

    def test_cost(self):
        np.testing.assert_allclose(rs.cost(np.full(3, 100.), 1300),
                                   rs.RTT + 40*1.3*rs.US_PER_POINT)
        self.assertTrue((rs.cost(np.full(3, 100.), 1300, True) <
                         rs.cost(np.full(3, 100.), 1300)).all())


if __name__ == "__main__":
    unittest.main()
