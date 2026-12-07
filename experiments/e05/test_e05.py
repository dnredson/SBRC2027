"""Tests for E0.5 schedules and the frozen-model loader."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from freshbind.frozen import load_e05  # noqa: E402
from freshbind.testbed.e05_profiles import MEANS, PROFILES, schedule  # noqa: E402


class ScheduleTest(unittest.TestCase):
    def test_means_bounds_determinism(self):
        for p in PROFILES:
            for m in MEANS:
                for seed in (201, 202, 203):
                    s = schedule(p, m, seed)
                    self.assertEqual(len(s), 300)
                    self.assertAlmostEqual(sum(s) / 300, m, delta=0.005)
                    self.assertTrue(all(0 <= v <= 1 for v in s))
                    self.assertEqual(s, schedule(p, m, seed))

    def test_differs_from_training_shapes(self):
        per = schedule("periodic", 0.5, 201)
        self.assertGreater(len(set(per)), 10)                   # sinusoid, not a 2-level square wave
        rnd = schedule("random", 0.5, 202)
        self.assertFalse(set(rnd) <= {0.1, 0.3, 0.7, 0.9})      # continuous levels, not E0.2's set


class FrozenTest(unittest.TestCase):
    def test_all_e05_models_load(self):
        models = dict(load_e05(str(ROOT / "models")))
        self.assertEqual(set(models), {"age_only", "fb_stat", "gb_a3", "rf_a3", "gb_a6", "stat_age", "constant"})
        sample = dict(age_s=3.0, last_cpu=20.0, msg_absdelta_mean=float("nan"))
        for m in models.values():
            self.assertTrue(0 <= m.predict_one(sample) <= 100)


if __name__ == "__main__":
    unittest.main()
