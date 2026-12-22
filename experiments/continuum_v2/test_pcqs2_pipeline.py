"""P-CQS v2 pipeline tests: sign convention of the analysis (registered correction), criteria, and a loopback
functional test of the collection driver (two local workers, a few seconds; software test only, no data kept).
python3 -m unittest experiments.continuum_v2.test_pcqs2_pipeline   (the analysis tests need scipy: run with .venv)
"""
import socket
import subprocess
import sys
import os
import unittest

from experiments.continuum_v2 import pcqs2 as P

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def fake_rec(work_right=True, n_probes=60):
    """mist: long queue of LIGHT jobs (count says busy, work says nearly free); fog idle.  Realised J: mist better."""
    tel = []
    for site, node, q, work in (("mist", "mist-ros", 6, 10.0), ("fog", "fog-jetson", 0, 0.0)):
        for k in range(1, 4 * 200):
            t = 1000.0 + 0.25 * k
            tel.append(dict(node=node, seq=k, q_n=q, q_wait=max(0, q - 1), q_run=min(q, 1), q_end=0, q_svc_ms=20.0,
                            q_ts=t, send_ts=t, sample_ts=t, recv_ts_ctl=t + 0.01,
                            q_wnext_ms=work if (work_right or site == "fog") else 400.0, q_cls={"low": q}))
    probes = []
    for j in range(n_probes):
        t = 1000.0 + 70 + 2.0 * j
        for site, e2e in (("mist", 0.120), ("fog", 0.290)):
            probes.append(dict(site=site, j=j, klass="medium", t_send=t, t_recv=t + e2e, ok=True))
    return dict(name="fake", run=dict(phase="screen", load=0.8, hetero="pi_heavy", seed=1, warmup_s=60),
                t0_ctl=1000.0, probes=probes, telemetry=tel, background=[], checks={},
                clocks={s: dict(offset_s=0.0, rtt_ms=5.0) for s in P.SITES})


SVC = {"mist": {"low": 16.1, "medium": 64.8, "mix": 40.0}, "fog": {"low": 54.3, "medium": 205.0, "mix": 130.0}}


class AnalysisSign(unittest.TestCase):
    def test_positive_c_means_work_advantage(self):
        try:
            from experiments.continuum_v2 import pcqs2_analyze as A
        except ImportError:
            self.skipTest("scipy not available in this interpreter")
        r = A.analyse_run(fake_rec(True), SVC)
        c = r["contrasts"]["all"]
        # count_mix: mist 5+64.8+6*40=309.8 vs fog 5+205=210 -> picks fog (J 290); work_age: picks mist (J 120)
        self.assertAlmostEqual(c["C1"], 290 - 120, places=6)
        self.assertGreater(c["C1"], 0)
        self.assertAlmostEqual(c["C3"], c["C1"] - c["C2"])
        r2 = A.analyse_run(fake_rec(False), SVC)
        self.assertLessEqual(r2["contrasts"]["all"]["C1"], 0)          # wrong work report: no advantage

    def test_holm_and_tci(self):
        try:
            from experiments.continuum_v2 import pcqs2_analyze as A
        except ImportError:
            self.skipTest("scipy not available in this interpreter")
        self.assertEqual(A.holm([0.01, 0.04, 0.03, 0.5]), [0.04, 0.09, 0.09, 0.5])
        t = A.tci([1.0, 2.0, 3.0])
        self.assertAlmostEqual(t["mean"], 2.0)
        self.assertAlmostEqual(t["hi"] - 2.0, 4.302652729911275 * 1.0 / 3 ** 0.5, places=6)


class LoopbackDriver(unittest.TestCase):
    """drive() against two LOCAL workers (software test of the collection path only)."""

    def test_drive_records(self):
        from experiments.continuum_v2 import pcqs2_run as R
        procs, nodes = [], {}
        try:
            for s in P.SITES:
                sk = socket.socket()
                sk.bind(("127.0.0.1", 0))
                port = sk.getsockname()[1]
                sk.close()
                p = subprocess.Popen([sys.executable, "-m", "freshbind.testbed.worker", "--node", s, "--bind",
                                      "127.0.0.1", "--port", str(port), "--slots", "1", "--queue-detail"], cwd=ROOT,
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, universal_newlines=True)
                self.assertIn("listening", p.stdout.readline())
                procs.append(p)
                nodes[s] = dict(host="127.0.0.1", port=port)
            run = dict(seed=11, warmup_s=1.0, duration_s=5.0, rho={"mist": 0.05, "fog": 0.05},
                       probe_every_s=1.0, probe_jitter_s=0.2)
            recs, prec, hashes, t0 = R.drive(nodes, run, 6.0)
            self.assertTrue(recs)
            self.assertTrue(all(r["ok"] for r in recs + prec))
            pairs = {}
            for p in prec:
                pairs.setdefault(p["j"], []).append(p)
            self.assertTrue(pairs)
            for j, v in pairs.items():
                self.assertEqual(sorted(x["site"] for x in v), sorted(P.SITES))
                self.assertLess(abs(v[0]["t_send"] - v[1]["t_send"]), 0.05)      # same instant
                self.assertEqual(v[0]["klass"], v[1]["klass"])
            self.assertTrue(all(p["t_sched"] >= 1.0 for p in prec))              # probes only after warmup
            c = R.clock_probe(nodes["mist"], k=3)
            self.assertLess(abs(c["offset_s"]), 0.01)
        finally:
            for p in procs:
                p.terminate()
                p.wait(10)


if __name__ == "__main__":
    unittest.main()
