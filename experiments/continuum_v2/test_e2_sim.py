"""Offline checks of the E2 simulator: exactness, causality, imposed schedules, determinism."""
import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
import experiments.continuum_v2.e2_sim as E  # noqa: E402

CELL = dict(load="high", var="V2", T=1.0, demand="medium", rtt=90.0)
KW = dict(best="ewma", const="cloud", rho={"mist": 0.8, "fog": 0.9, "cloud": 0.6})


class E2Sim(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.w = E.World(1000, CELL)

    def test_design(self):
        cs = E.cells()
        self.assertEqual(len(cs), 24)
        for c in cs:     # I = ABCD
            sign = lambda k, lv: 1 if c[k] == E.LEVELS[k][1] else -1  # noqa: E731
            self.assertEqual(sign("load", 0) * sign("var", 0) * sign("T", 0) * sign("demand", 0), 1)

    def test_world_deterministic_and_crn_across_rtt(self):
        a = E.World(1000, CELL)
        b = E.World(1000, dict(CELL, rtt=120.0))
        self.assertEqual(a.requests, b.requests)
        self.assertEqual(a.bg["mist"], b.bg["mist"])

    def test_oracle_exact_and_prediction_exact(self):
        for rule in ("O_INST", "EWMA"):
            recs = E.Sim(self.w, "CL", rule, **KW).run()
            for r in recs:
                self.assertAlmostEqual(r["J"], r["J_pred"], places=6)
                self.assertGreaterEqual(r["J"], r["oracle_J"] - 1e-6)
            if rule == "O_INST":
                self.assertTrue(all(abs(r["J"] - r["oracle_J"]) < 1e-6 for r in recs))

    def test_snapshots_causal(self):
        for mode, rule, extra in (("CL", "PC", dict(age=0.5)), ("AU", "PC", dict(latency=0.35, inval="ctx")),
                                  ("OL", "BEST", dict(open_rules=[("PC", 1.0), ("BAYES", 0.25)]))):
            sim = E.Sim(self.w, mode, rule, **dict(KW, **extra))
            sim.run()
            self.assertTrue(sim.snap_log)
            self.assertTrue(all(used <= t + 1e-12 for t, used in sim.snap_log))
            self.assertTrue(all(resp <= now + 1e-12 for now, resp in sim.pred.audit))

    def test_fixed_age_contexts(self):
        recs = E.Sim(self.w, "CL", "EWMA", age=0.5, **KW).run()
        ctx = [r for r in recs if r["src"] == "ctx"]
        self.assertGreater(len(ctx), 0.95 * len(recs))
        self.assertTrue(all(abs(r["age"] - 0.5) < 1e-9 for r in ctx))

    def test_imposed_schedule_reproduces_source(self):
        for inv in ("ctx", "unc"):
            src = E.Sim(self.w, "AU", "EWMA", latency=0.35, inval=inv, **KW)
            recs = src.run()
            sched = dict(calls=src.calls, use={r["rid"]: (("cache", r["t_avail"]) if r["src"] == "cache"
                                                          else ("fallback", None)) for r in recs})
            rep = E.Sim(self.w, "AU", "EWMA", latency=0.35, inval=inv, imposed=sched, **KW).run()
            self.assertEqual([(r["rid"], r["site"], round(r["J"], 9)) for r in rep],
                             [(r["rid"], r["site"], round(r["J"], 9)) for r in recs])

    def test_cache_never_before_available(self):
        for inv in ("ttl", "ctx", "unc"):
            recs = E.Sim(self.w, "AU", "PC", latency=0.35, inval=inv, **KW).run()
            c = [r for r in recs if r["src"] == "cache"]
            self.assertTrue(c)
            self.assertTrue(all(r["t_req"] >= r["t_avail"] - 1e-12 and r["age"] >= 0.35 - 1e-9 for r in c))


if __name__ == "__main__":
    unittest.main()
