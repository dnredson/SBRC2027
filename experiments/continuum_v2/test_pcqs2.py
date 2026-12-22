"""Prospective tests of the P-CQS v2 plan and offline evaluation (synthetic data; no device).
python3 -m unittest experiments.continuum_v2.test_pcqs2
"""
import random
import unittest

from experiments.continuum_v2 import pcqs2 as P

SVC = {"mist": {"low": 20.2, "medium": 86.1}, "fog": {"low": 67.5, "medium": 268.9}}


def stream(site, n, q_of_t, work_of_t, delay=0.01):
    out = []
    for k in range(n):
        t = 0.25 * k
        out.append(dict(node=site, seq=k + 1, sample_ts=t, send_ts=t, q_ts=t, recv_ts_ctl=t + delay, q_n=q_of_t(t),
                        q_wait=max(0, q_of_t(t) - 1), q_svc_ms=50.0, q_run=min(1, q_of_t(t)),
                        q_wnext_ms=work_of_t(t), q_cls={"low": q_of_t(t)}))
    return out


class Plan(unittest.TestCase):
    def test_plan_common_seeds_and_order(self):
        p = P.make_plan()
        self.assertEqual(p["sha256"], P.make_plan()["sha256"])
        self.assertEqual(p["status"], "prepared-not-executed")
        for phase in ("dev", "screen"):
            for rep in range(P.PHASES[phase]):
                blk = [r for r in p["runs"] if r["phase"] == phase and r["rep"] == rep]
                self.assertEqual(len(blk), 4)
                self.assertEqual(len({r["seed"] for r in blk}), 1)       # common exogenous seed in the block
        dev = {r["seed"] for r in p["runs"] if r["phase"] == "dev"}
        scr = {r["seed"] for r in p["runs"] if r["phase"] == "screen"}
        self.assertFalse(dev & scr)                                       # development seeds never reused

    def test_execute_refuses(self):
        class A:
            authorized, plan_sha = "", ""
        with self.assertRaises(SystemExit):
            P.execute(A())

    def test_arrivals_nested_across_rho(self):
        lo = P.arrival_stream(7, "mist", 300, 0.4, SVC["mist"])
        hi = P.arrival_stream(7, "mist", 300, 0.8, SVC["mist"])
        self.assertTrue(set(lo) <= set(hi))                                # thinning: common random numbers
        rate = len(hi) / 300.0
        self.assertAlmostEqual(rate * (20.2 + 86.1) / 2e3, 0.8, delta=0.12)
        self.assertEqual(P.schedule_hash(lo), P.schedule_hash(P.arrival_stream(7, "mist", 300, 0.4, SVC["mist"])))


class Evaluation(unittest.TestCase):
    def setUp(self):
        self.svc = {s: dict(SVC[s], mix=(SVC[s]["low"] + SVC[s]["medium"]) / 2) for s in P.SITES}
        self.rtt = {"mist": 8.0, "fog": 2.0}

    def test_causal_delivery_only(self):
        msgs = stream("mist", 8, lambda t: 1, lambda t: 10.0, delay=0.3)
        # at t=0.5, messages sent at 0.25 and 0.5 are NOT yet delivered (0.55, 0.8): use the one sent at 0.0
        m = P.last_delivered(msgs, 0.5)
        self.assertEqual(m["seq"], 1)
        self.assertIsNone(P.last_delivered(msgs, 0.3))

    def test_thin_phases(self):
        msgs = stream("mist", 16, lambda t: 1, lambda t: 1.0)
        ph = P.thin(msgs, 1.0)
        self.assertEqual(sorted(len(v) for v in ph.values()), [4, 4, 4, 4])
        with self.assertRaises(ValueError):
            P.thin(msgs, 0.3)

    def test_rules_and_min_cancels(self):
        # mist has a long queue of light jobs (count says 'bad', work says 'fine'); fog is idle but slow
        streams = {"mist": stream("mist", 400, lambda t: 6, lambda t: 30.0),
                   "fog": stream("fog", 400, lambda t: 0, lambda t: 0.0)}
        probes = [dict(t_ctl=5.0 + 2 * k, klass="medium", J={"mist": 130.0, "fog": 272.0}) for k in range(20)]
        rows, missing = P.evaluate(probes, streams, self.rtt, self.svc)
        self.assertEqual(missing, 0)
        self.assertEqual(rows[0]["work@0.25"], 130.0)                    # work picks mist
        self.assertEqual(rows[0]["count_cls@0.25"], 272.0)               # count x class picks fog
        c = P.run_contrasts(rows, [("count_cls@0.25", "work@0.25"), ("fixed:fog", "fixed:mist")])
        self.assertEqual(c["count_cls@0.25 - work@0.25"]["mean"], 142.0)
        g = P.switching_gain(rows)
        self.assertEqual((g["G"], g["CONST"]), (0.0, 130.0))           # G = CONST - O_INST >= 0

    def test_missing_telemetry_is_counted(self):
        streams = {"mist": stream("mist", 4, lambda t: 1, lambda t: 1.0), "fog": []}
        rows, missing = P.evaluate([dict(t_ctl=0.5, klass="low", J={"mist": 1.0, "fog": 2.0})], streams,
                                   self.rtt, self.svc)
        self.assertEqual((len(rows), missing), (0, 1))

    def test_future_pairs_support(self):
        rng = random.Random(1)
        s = [(i * 1.0, rng.randrange(6)) for i in range(300)]
        for h in (0.1, 0.25, 0.5):
            self.assertEqual(P.future_pairs(s, h, 1.0), [])               # unsupported, never self-pairs
        self.assertTrue(all(dt > 0 for _, _, dt in P.future_pairs(s, 2.0, 1.0)))

    def test_byte_matching_and_sizing(self):
        msgs = stream("mist", 40, lambda t: 2, lambda t: 25.0)
        b = P.byte_matched_interval(msgs)
        self.assertLess(b["bytes_count"], b["bytes_work"])
        self.assertLessEqual(b["interval_count_s"], 1.0)
        n, raw = P.n_runs(sd=3.0, delta=2.0)
        self.assertEqual(raw, 19)
        self.assertEqual(n, 10)                                           # capped: reported as underpowered


if __name__ == "__main__":
    unittest.main()
