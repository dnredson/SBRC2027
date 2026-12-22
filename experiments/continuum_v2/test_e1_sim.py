"""Offline checks of the E1 simulator: Oracle exactness, causality, cache timing, determinism."""
import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
import experiments.continuum_v2.e1_sim as E  # noqa: E402


class E1Sim(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.w = E.World(101)

    def test_world_deterministic(self):
        a, b = E.World(101), E.World(101)
        self.assertEqual(a.requests, b.requests)
        self.assertEqual(a.bg["mist"][:50], b.bg["mist"][:50])

    def test_oracle_exact_pointwise(self):
        recs = E.Sim(self.w, dict(kind="oracle"), "ewma").run()
        for r in recs:      # the counterfactual Oracle value is the realised outcome of its own choice
            self.assertAlmostEqual(r["J"], r["oracle_inst_J"], places=6)

    def test_prediction_at_dispatch_exact(self):
        for p in (dict(kind="heur"), dict(kind="oracle_delay")):
            recs = E.Sim(self.w, p, "ewma", fixed_delay_ms=50.0).run()
            for r in recs:
                self.assertAlmostEqual(r["e2e_ms"], r["e2e_pred_ms"], places=6)

    def test_no_policy_beats_instant_oracle_pointwise_at_arrival(self):
        recs = E.Sim(self.w, dict(kind="heur"), "ewma").run()
        self.assertTrue(all(r["J"] >= r["oracle_inst_J"] - 1e-6 for r in recs))

    def test_snapshots_are_causal(self):
        sim = E.Sim(self.w, dict(kind="heur"), "ewma")
        seen = []
        orig = sim.snapshot

        def spy(t):
            s = orig(t)
            seen.append((t, s))
            return s
        sim.snapshot = spy
        sim.run()
        self.assertTrue(seen)
        for t, s in seen:
            self.assertNotIn("hidden", s)
            for site in s["sites"]:
                self.assertTrue(all(a >= E.REPORT_DELAY_S - 1e-9 for a in site["hist_age_s"]))

    def test_cache_used_only_after_available(self):
        llm = E.LLMDecider(mock=True)
        for trig in ("ttl", "ctx", "unc"):
            sim = E.Sim(self.w, dict(kind="ant", trigger=trig, decider="llm"), "ewma", llm=llm)
            recs = sim.run()
            cached = [r for r in recs if r["src"].startswith("cache_")]
            self.assertTrue(cached, trig)
            for r in cached:
                self.assertGreaterEqual(r["t_dispatch"], r["t_avail"] - 1e-12)
                self.assertGreaterEqual(r["age_at_use_s"], 0.0)
                self.assertEqual(r["decision_ms"], 0.0)      # anticipation: no latency on the critical path

    def test_sync_latency_on_critical_path(self):
        llm = E.LLMDecider(mock=True)
        recs = E.Sim(self.w, dict(kind="llm_sync"), "ewma", llm=llm).run()
        self.assertTrue(all(r["decision_ms"] > 100 for r in recs))


if __name__ == "__main__":
    unittest.main()
