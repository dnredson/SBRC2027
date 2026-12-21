"""Tests for the pre-registered E0.6b analysis (run before any confirmatory data)."""
import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import analyze as A  # noqa: E402
from freshbind.decision_rule import score, score_np  # noqa: E402
from freshbind.dfunction import LAGS_S, predict  # noqa: E402
from freshbind.testbed.e06b_profiles import AMPLITUDES_PP, DYNAMICS, LEVELS, schedule  # noqa: E402


class TEBTest(unittest.TestCase):
    def test_vectorised_matches_device_predict_with_quantisation(self):
        rng = np.random.default_rng(0)
        n = 3000
        d = {"age_s": rng.uniform(0, 40, n)}
        for l in LAGS_S:
            d["b120_D%g" % l] = np.sort(rng.uniform(0, 40, (n, len(LAGS_S))), axis=1)[:, LAGS_S.index(l)]
        d["b120_D5"][:50] = np.nan                                       # exercise the ragged path
        out = A.te_b_vec(d)
        for i in range(n):
            q = [None if np.isnan(d["b120_D%g" % l][i]) else round(min(max(d["b120_D%g" % l][i], 0), 127) * 2) / 2
                 for l in LAGS_S]
            self.assertAlmostEqual(out[i], predict(q, float(d["age_s"][i])), places=9)


class BootstrapTest(unittest.TestCase):
    def test_instances_use_distinct_physical_runs(self):
        rng = np.random.default_rng(1)
        n_runs, rows = 12, 40
        run_of_row = np.repeat(np.arange(n_runs), rows)
        rows_cat = np.arange(n_runs * rows)
        index = (rows_cat, np.arange(n_runs) * rows, np.full(n_runs, rows))
        true = rng.uniform(1, 5, len(rows_cat))
        S = {p: true + rng.normal(0, .1, len(true)) for p in A.POLICIES}
        S["oracle"] = true
        draws = np.array([0, 0, 0, 1, 1, 2, 3, 3, 4])                # a resample with multiplicity
        dbg = {}
        res = A.simulate(draws, index, S, true, 2000, 3, rng, debug=dbg)
        self.assertEqual(res["oracle"], 0.0)
        rid, picks = dbg["rid"], dbg["picks"]
        self.assertTrue(np.all((rid[:, 0] != rid[:, 1]) & (rid[:, 0] != rid[:, 2]) & (rid[:, 1] != rid[:, 2])))
        self.assertTrue(np.all(run_of_row[picks] == rid))          # each pick belongs to its drawn run
        self.assertTrue(set(np.unique(rid)) <= set(draws))         # only resampled runs are used


class DecisionRuleTest(unittest.TestCase):
    def test_monotone_and_heuristic_bounds(self):
        C = np.linspace(-5, 105, 45)
        R = np.linspace(0, 50, 26)
        S = np.array([[score(c, r) for r in R] for c in C])
        self.assertTrue(np.all(np.diff(S, axis=0) >= -1e-9))
        self.assertTrue(np.all(np.diff(S, axis=1) >= -1e-9))
        F = score_np(np.repeat(C, len(R)), np.tile(R, len(C))).reshape(S.shape)
        self.assertTrue(np.all(np.diff(F, axis=1) >= -1e-9))
        self.assertLess(np.max(np.abs(S / F - 1)), 0.05)


class ScheduleTest(unittest.TestCase):
    def test_all_120_schedules(self):
        for dyn in DYNAMICS:
            for m in LEVELS:
                for a in AMPLITUDES_PP:
                    for dev in ("ros", "jetson", "luffyub"):
                        s = schedule(dyn, m, a, 301, dev)
                        self.assertEqual(len(s), 300)
                        self.assertAlmostEqual(sum(s) / 300, m, delta=0.005)
                        self.assertTrue(0 <= min(s) and max(s) <= 1)


if __name__ == "__main__":
    unittest.main()
