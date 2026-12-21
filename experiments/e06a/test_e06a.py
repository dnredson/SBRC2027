"""E0.6a tests: feature causality, replay invariants, device/offline equivalence."""
import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from features import local_features, message_features, replay_index, trace_rows  # noqa: E402
from freshbind.dfunction import DTracker, predict  # noqa: E402


def synthetic_trace(n=1600, seed=0):
    rng = np.random.default_rng(seed)
    t = np.arange(1, n + 1) * 0.25 + rng.normal(0, 0.002, n)
    u = np.clip(50 + np.cumsum(rng.normal(0, 2, n)), 0, 100)
    return t, u


class CausalityTest(unittest.TestCase):
    def test_local_features_ignore_future(self):
        t, u = synthetic_trace()
        obs = np.arange(300, 1500, 37)
        cut = 900
        base = local_features(t, u, obs, 120)
        u2 = u.copy()
        u2[cut + 1:] = np.random.default_rng(9).uniform(0, 100, len(u) - cut - 1)
        pert = local_features(t, u2, obs, 120)
        past = obs <= cut
        for k in base:
            np.testing.assert_array_equal(base[k][past], pert[k][past], err_msg=k)

    def test_message_features_ignore_future_messages(self):
        t, u = synthetic_trace()
        sent, _, _ = replay_index(t, 5, 0)
        base = message_features(t, u, sent)
        u2 = u.copy()
        cut = sent[50]
        u2[cut + 1:] += 37.0
        pert = message_features(t, u2, sent)
        for k in base:
            np.testing.assert_array_equal(base[k][:51], pert[k][:51], err_msg=k)

    def test_observation_precedes_decision(self):
        t, u = synthetic_trace()
        rows = trace_rows(t, u, dict(run="x"), np.random.default_rng(0), 10 ** 9)
        self.assertTrue(np.all(rows["age_s"] >= 0))
        self.assertTrue(np.all(rows["observation_row"] <= rows["decision_row"]))


class DeviceEquivalenceTest(unittest.TestCase):
    def test_dtracker_matches_offline_on_regular_samples(self):
        n = 1600
        t = np.arange(1, n + 1) * 0.25            # perfectly regular: count window == time window
        u = np.clip(50 + np.cumsum(np.random.default_rng(3).normal(0, 2, n)), 0, 100)
        obs = np.arange(600, n, 53)
        off = local_features(t, u, obs, 120)
        tr = DTracker(window_s=120)
        j = 0
        for i, x in enumerate(u):
            tr.update(float(x))
            if j < len(obs) and i == obs[j]:
                snap = tr.snapshot()
                for lag, v in zip((0.25, 1, 2, 5, 10, 15, 30), snap):
                    self.assertAlmostEqual(v, off["D%g" % lag][j], places=9)
                j += 1

    def test_predict_matches_offline_lin_cap(self):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from evaluate_dev import te_b
        curve = [1.0, 3.0, 5.0, None, 9.0, 10.0, 11.0]
        lags = (0.25, 1, 2, 5, 10, 15, 30)
        ages = np.array([0.1, 0.25, 0.7, 3.0, 7.0, 25.0, 40.0])
        d = {"age_s": ages}
        for l, v in zip(lags, curve):
            d["b120_D%g" % l] = np.full(len(ages), np.nan if v is None else v)
        off = te_b(d, dict(window=120, interp="lin", extrap="cap"), np.zeros(len(ages)))
        dev = [predict(curve, a) for a in ages]
        np.testing.assert_allclose(off, dev, atol=1e-9)


class OnlineFeatureEquivalenceTest(unittest.TestCase):
    def test_message_features_match_offline(self):
        from freshbind.causal_features import message_features as online
        t, u = synthetic_trace()
        sent, _, _ = replay_index(t, 5, 0)
        off = message_features(t, u, sent)
        for j in range(0, len(sent), 7):
            lo = max(0, j - 7)
            on = online(u[sent[lo:j + 1]].tolist(), t[sent[lo:j + 1]].tolist())
            for k, v in off.items():
                a, b = on["a_" + k], v[j]
                if np.isnan(b):
                    self.assertTrue(np.isnan(a), (k, j))
                else:
                    self.assertAlmostEqual(a, b, places=8, msg=(k, j))

    def test_local_descriptor_matches_offline(self):
        from freshbind.causal_features import LocalDescriptor
        n = 1200
        t = np.arange(1, n + 1) * 0.25
        u = np.clip(50 + np.cumsum(np.random.default_rng(5).normal(0, 2, n)), 0, 100)
        obs = np.arange(500, n, 61)
        off60 = local_features(t, u, obs, 60)
        off120 = local_features(t, u, obs, 120)
        ld, j = LocalDescriptor(), 0
        for i in range(n):
            ld.update(float(t[i]), float(u[i]))
            if j < len(obs) and i == obs[j]:
                s = ld.snapshot()
                for k in ("std", "center", "slope", "ac1", "ac4", "mean"):
                    self.assertAlmostEqual(s["b60_" + k], off60[k][j], places=6, msg=k)
                for lag in (0.25, 1, 2, 5, 10, 15, 30):
                    self.assertAlmostEqual(s["b60_D%g" % lag], off60["D%g" % lag][j], places=8)
                    self.assertAlmostEqual(s["b120_D%g" % lag], off120["D%g" % lag][j], places=8)
                j += 1


if __name__ == "__main__":
    unittest.main()
