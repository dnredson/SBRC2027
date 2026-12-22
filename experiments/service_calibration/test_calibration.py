"""Tests for the service-calibration runner, instrumentation and registered analysis."""
import collections
import json
import os
import subprocess
import sys
import unittest
from concurrent.futures import ProcessPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import run_calibration as R  # noqa: E402
import analyze as A  # noqa: E402
from freshbind.testbed import worker as W  # noqa: E402
from freshbind.testbed.common import PerCoreSampler  # noqa: E402

MATRIX = json.load(open(os.path.join(ROOT, "configs", "testbed", "matrix.service-calibration.json")))


class Plan(unittest.TestCase):
    def test_108_configurations_each_once(self):
        plan = R.plan_summary(MATRIX)
        self.assertEqual(len(plan), 108)
        keys = collections.Counter((p["session"], p["device"], p["level"], p["mechanism"]) for p in plan)
        self.assertEqual(set(keys.values()), {1})
        self.assertEqual(len(set(p["session"] for p in plan)), 3)

    def test_full_load_within_safety_limit_including_settle(self):
        for p in R.plan_summary(MATRIX):
            if p["level"] >= 100:
                self.assertLessEqual(p["settle_s"] + p["measure_s"], 60)
                self.assertGreater(p["settle_s"], 0)
            else:
                self.assertEqual((p["settle_s"], p["measure_s"]), (30, 120))

    def test_sessions_have_independent_orders(self):
        orders = [tuple(R.step_list(MATRIX, s, "mist-ros")) for s in MATRIX["sessions"]]
        self.assertEqual(len(set(orders)), 3)

    def test_session_seeds_distinct_and_unused(self):
        seeds = [s["seed"] for s in MATRIX["sessions"]]
        self.assertEqual(len(set(seeds)), 3)
        self.assertTrue(all(84100 < s < 84190 for s in seeds))


class Loadgen(unittest.TestCase):
    def test_full_load_cap_enforced(self):
        p = subprocess.run([sys.executable, os.path.join(ROOT, "freshbind", "testbed", "loadgen.py"), "--generator",
                            "step", "--profile", "stable", "--intensity", "100", "--seed", "1", "--duration", "61"],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("full load limited", p.stderr)

    def test_step_trace_constant(self):
        p = subprocess.run([sys.executable, os.path.join(ROOT, "freshbind", "testbed", "loadgen.py"), "--generator",
                            "step", "--profile", "stable", "--intensity", "75", "--seed", "1", "--duration", "150",
                            "--emit-trace"], stdout=subprocess.PIPE, universal_newlines=True, check=True)
        tr = json.loads(p.stdout)["trace"]
        self.assertEqual(len(tr), 150)
        self.assertEqual(set(tr), {75.0})


class Instrumentation(unittest.TestCase):
    def test_per_core_sampler(self):
        s = PerCoreSampler()
        out = s.sample()
        self.assertEqual(len(out), os.cpu_count())
        self.assertTrue(all(0 <= v <= 100 for v in out.values()))

    def test_execute_returns_instrumentation(self):
        start, end, result, ms, inst = W._execute("synthetic", dict(iterations=1000))
        for k in ("exec_cpu_ms", "child_mono_start", "child_mono_end", "cpu_at_start", "cpu_at_end", "child_allowed"):
            self.assertIn(k, inst)
        self.assertGreaterEqual(inst["child_mono_end"], inst["child_mono_start"])
        self.assertAlmostEqual(ms, (inst["child_mono_end"] - inst["child_mono_start"]) * 1000, places=6)

    def test_affinity_applies_to_every_child_and_is_verified(self):
        class S(object):
            pass
        srv = S()
        srv.pool = ProcessPoolExecutor(2)
        try:
            for f in [srv.pool.submit(W._execute, "synthetic", dict(iterations=10)) for _ in range(8)]:
                f.result()
            srv.base_affinity = sorted(os.sched_getaffinity(0))
            core = srv.base_affinity[-1]
            r = W.set_affinity(srv, [core])
            self.assertEqual(r["n_children"], 2)
            self.assertTrue(all(v == str(core) for v in r["pids"].values()))
            out = srv.pool.submit(W._execute, "synthetic", dict(iterations=10)).result()[4]
            self.assertEqual(out["child_allowed"], str(core))
            self.assertEqual(out["cpu_at_start"], core)
            r = W.set_affinity(srv, None)
            self.assertTrue(all(R.parse_list(v) == set(srv.base_affinity) for v in r["pids"].values()))
        finally:
            os.sched_setaffinity(0, set(srv.base_affinity))
            srv.pool.shutdown()


def synthetic(slope, noise_by_session, devices=("mist-ros",), mech="M1"):
    """Step summaries + requests with s = 20 + slope*max(0,u-50) (+ session offset)."""
    stepsum, reqs = [], []
    for si, sess in enumerate(("C1", "C2", "C3")):
        for d in devices:
            for k, lvl in enumerate((0, 25, 50, 75, 90, 100)):
                s_true = 20 + slope * max(0, lvl - 50) + noise_by_session[si]
                rows = [dict(session=sess, device=d, step=k, level=lvl, mechanism=mech, ok=True, points=1300,
                             us_per_point=12.55, u=float(lvl), exec_ms=s_true + (j % 3 - 1) * 0.1) for j in range(20)]
                reqs.extend(rows)
                stepsum.append(dict(session=sess, device=d, step=k, level=lvl, mechanism=mech, u=float(lvl),
                                    exec_ms=dict(median=s_true), net_ms=3.0, dispatch_ms=s_true + 3.0))
    return stepsum, reqs


class Analysis(unittest.TestCase):
    M = dict(devices=["mist-ros"], mechanisms=["M1"], levels=[0, 25, 50, 75, 90, 100],
             sessions=[{"name": "C1"}, {"name": "C2"}, {"name": "C3"}])

    def test_pwl_recovers_knee(self):
        m = A.fit_pwl_fixed([(u, 20 + 0.5 * max(0, u - 50)) for u in (0, 25, 50, 75, 90, 100)], 50)
        self.assertAlmostEqual(m["a"], 20, places=6)
        self.assertAlmostEqual(m["b1"], 0.0, places=6)
        self.assertAlmostEqual(m["b2"], 0.5, places=6)

    def test_pwl_represents_dvfs_decrease(self):
        f = lambda u: 38 - 0.4 * min(u, 50) + 0.1 * max(0, u - 50)   # slow when idle (low clock), rising later
        m = A.fit_pwl_fixed([(u, f(u)) for u in (0, 25, 50, 75, 90, 100)], 50)
        for u in (0, 30, 50, 80, 100):
            self.assertAlmostEqual(A.pwl_eval(m, u), f(u), places=6)

    def test_eligible_when_cpu_informative(self):
        st, rq = synthetic(0.5, (0.0, 0.3, -0.3))
        v = A.validate(st, rq, self.M)
        self.assertTrue(v["mist-ros/M1"]["eligibility"]["pwl"]["eligible"])
        self.assertEqual(v["mist-ros/M1"]["chosen"], "pwl")
        self.assertEqual(len(v["mist-ros/M1"]["loso"]), 3)

    def test_const_retained_when_cpu_uninformative(self):
        st, rq = synthetic(0.0, (0.0, 0.3, -0.3))
        v = A.validate(st, rq, self.M)
        self.assertFalse(v["mist-ros/M1"]["eligibility"]["pwl"]["eligible"])
        self.assertEqual(v["mist-ros/M1"]["chosen"], "const")

    def test_load_effect_classes(self):
        st, _ = synthetic(0.5, (0, 0, 0))
        self.assertEqual(A.load_effect(st, self.M)["mist-ros/M1"]["classification"], "present")
        st, _ = synthetic(0.0, (0, 0.2, -0.2))
        self.assertEqual(A.load_effect(st, self.M)["mist-ros/M1"]["classification"], "evidence_of_absence")
        st, _ = synthetic(0.04, (0, 0, 0))     # +2 ms at 100 %: above margin 1 ms
        self.assertEqual(A.load_effect(st, self.M)["mist-ros/M1"]["classification"], "present")
        st, _ = synthetic(0.0, (0, 0, 0))
        for s in st:
            if s["session"] == "C2" and s["level"] == 100:
                s["exec_ms"]["median"] += 5      # one session only
        self.assertEqual(A.load_effect(st, self.M)["mist-ros/M1"]["classification"], "inconclusive")

    def test_no_selection_of_parameters_on_test_session(self):
        st, rq = synthetic(0.5, (0.0, 0.0, 5.0))
        v = A.validate(st, rq, self.M)
        for f in v["mist-ros/M1"]["loso"]:
            self.assertNotIn(f["held_out"], f["model"].get("training_sessions", []))
            # the model of a fold must not change when the held-out session's data change
        st2, rq2 = synthetic(0.5, (0.0, 0.0, 50.0))
        v2 = A.validate(st2, rq2, self.M)
        f1 = [f for f in v["mist-ros/M1"]["loso"] if f["held_out"] == "C3"][0]["model"]
        f2 = [f for f in v2["mist-ros/M1"]["loso"] if f["held_out"] == "C3"][0]["model"]
        self.assertEqual(f1, f2)


if __name__ == "__main__":
    unittest.main()
