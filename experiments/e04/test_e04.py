"""Unit tests for E0.4 and the testbed building blocks (run on the desktop)."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from build_msg_history import message_history  # noqa: E402
from freshbind.portable_trees import PortableTrees, export  # noqa: E402
from freshbind.stat_model import StatModel  # noqa: E402
from freshbind.testbed import campaign, loadgen, reqgen  # noqa: E402
from freshbind.testbed.policies import POLICIES, NodeView  # noqa: E402


class PortableTreesTest(unittest.TestCase):
    def test_matches_sklearn_with_missing_values(self):
        from ablation import estimator
        rng = np.random.default_rng(0)
        x = rng.uniform(0, 100, (3000, 3))
        x[rng.random(3000) < .3, 2] = np.nan
        y = np.abs(np.nan_to_num(x[:, 2], nan=10) * .3 + x[:, 0] * .1 + rng.normal(0, 2, 3000))
        names = ("age_s", "last_cpu", "msg_std")
        for family in ("boosting", "forest"):
            pipe = estimator(family).fit(x, y)
            port = PortableTrees(json.dumps(export(pipe, names)))
            sk = np.clip(pipe.predict(x[:400]), 0, 100)
            pp = [port.predict_one(dict(zip(names, map(float, row)))) for row in x[:400]]
            self.assertLess(np.max(np.abs(sk - pp)), 1e-9, family)


class StatModelTest(unittest.TestCase):
    def test_roundtrip_and_shrinkage(self):
        rng = np.random.default_rng(1)
        cols = dict(age_s=rng.uniform(0, 30, 5000), last_cpu=rng.uniform(0, 100, 5000),
                    msg_absdelta_mean=np.where(rng.random(5000) < .2, np.nan, rng.uniform(0, 20, 5000)))
        y = cols["age_s"] + rng.normal(0, 1, 5000)
        m = StatModel.fit(cols, y, ("age_s", "last_cpu", "msg_absdelta_mean"))
        m2 = StatModel.from_json(m.to_json())
        sample = dict(age_s=12.0, last_cpu=55.0, msg_absdelta_mean=float("nan"))
        self.assertEqual(m.predict_one(sample), m2.predict_one(sample))
        unseen = dict(age_s=1e6, last_cpu=-5.0, msg_absdelta_mean=1e9)  # falls back to priors
        self.assertTrue(np.isfinite(m2.predict_one(unseen)))


class CausalityTest(unittest.TestCase):
    def test_message_history_ignores_future(self):
        v = np.array([10., 40., 20., 80., 50., 60.])
        a = message_history(v)
        w = v.copy()
        w[4:] = [0., 100.]
        b = message_history(w)
        np.testing.assert_array_equal(a[:4], b[:4])
        self.assertTrue(np.isnan(a[0]).all())


class TestbedDeterminismTest(unittest.TestCase):
    def test_exogenous_traces_are_reproducible(self):
        self.assertEqual(loadgen.make_trace("burst", 50, 3, 120), loadgen.make_trace("burst", 50, 3, 120))
        self.assertNotEqual(loadgen.make_trace("burst", 50, 3, 120), loadgen.make_trace("burst", 50, 4, 120))
        for p in loadgen.PROFILES:
            tr = loadgen.make_trace(p, 50, 1, 600)
            self.assertTrue(all(0 <= v <= 100 for v in tr))
        self.assertEqual(reqgen.make_trace(5, 60, "low+high", 9), reqgen.make_trace(5, 60, "low+high", 9))

    def test_matrix_expansion_and_order(self):
        m = dict(fixed=dict(duration_s=10, interval_s=5), blocks=[
            dict(name="b", factors=dict(policy=["a", "b"], loss=[0, .1]), replicates=2)])
        runs = campaign.expand(m)
        self.assertEqual(len(runs), 8)
        self.assertEqual(len({r["run_id"] for r in runs}), 8)
        self.assertEqual([r["run_id"] for r in campaign.expand(m)], [r["run_id"] for r in runs])

    def test_manifest_verification(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "x.txt").write_text("hello")
            campaign.write_manifest(d)
            Path(d, "DONE").touch()
            self.assertTrue(campaign.verify(d))
            Path(d, "x.txt").write_text("tampered")
            self.assertFalse(campaign.verify(d))


class PolicyTest(unittest.TestCase):
    def nodes(self):
        a, b = NodeView("a", 1.0), NodeView("b", 1.0)
        a.last_cpu, a.sample_ts, a.history, a.ewma = 20.0, 100.0, [20.0, 20.0], 20.0
        b.last_cpu, b.sample_ts, b.history, b.ewma = 25.0, 129.0, [25.0, 25.0], 25.0
        return [a, b]

    def test_last_value_vs_risk_aware(self):
        nodes = self.nodes()
        self.assertEqual(POLICIES["last_value"](seed=0).select(nodes, 130.0)[0].name, "a")
        model_dir = str(ROOT / "models" / "freshbind-v0")
        if os.path.exists(model_dir):
            # 'a' is 30 s stale; the age-aware risk penalty should prefer the fresh node 'b'.
            pick = POLICIES["aoi_aware"](seed=0, model_dir=model_dir).select(nodes, 130.0)[0].name
            self.assertEqual(pick, "b")

    def test_expected_time_cost_tradeoff(self):
        edge, cloud = NodeView("edge", 1, 4, 2.0, 12.5), NodeView("cloud", 16, 1, 80.0, 0.79)
        for n, u in ((edge, 30.0), (cloud, 10.0)):
            n.last_cpu, n.sample_ts, n.history, n.ewma = u, 0.0, [u, u], u
        lv = POLICIES["last_value"](seed=0)
        self.assertEqual(lv.select([edge, cloud], 1.0, request=dict(params=dict(points=1300)))[0].name, "edge")
        self.assertEqual(lv.select([edge, cloud], 1.0, request=dict(params=dict(points=20000)))[0].name, "cloud")

    def test_round_robin_cycles(self):
        rr = POLICIES["round_robin"]()
        nodes = self.nodes()
        self.assertEqual([rr.select(nodes, 0)[0].name for _ in range(4)], ["a", "b", "a", "b"])


if __name__ == "__main__":
    unittest.main()
