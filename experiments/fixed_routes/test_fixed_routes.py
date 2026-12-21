#!/usr/bin/env python3
"""Tests of the fixed-route diagnostic: policy, shadow decision, matrix expansion and registered order."""
import csv
import json
import os
import subprocess
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
from freshbind.testbed.policies import NodeView, POLICIES  # noqa: E402
from freshbind.testbed import campaign  # noqa: E402

MATRIX = os.path.join(ROOT, "configs/testbed/matrix.fixed-routes.json")
DRAFT = os.path.join(ROOT, "experiments/service_calibration/fixed_routes_draft.csv")
ARM_NODE = {"fixed_pi": "mist-ros", "fixed_jetson": "fog-jetson", "fixed_cloud": "cloud-luffyub"}


def nodes(cpu_ros=80.0, cpu_jet=45.0, cpu_cloud=30.0):
    out = []
    for name, rtt, us, slots, cpu in (("mist-ros", 2.7, 12.55, 4, cpu_ros), ("fog-jetson", 6.1, 39.1, 2, cpu_jet),
                                      ("cloud-luffyub", 80.2, 0.79, 1, cpu_cloud)):
        n = NodeView(name, slots=slots, rtt_ms=rtt, us_per_point=us)
        n.last_cpu, n.sample_ts = cpu, 100.0
        out.append(n)
    return out


REQ = dict(params=dict(points=1300))


class TestPolicy(unittest.TestCase):
    def test_same_costs_and_shadow_as_last_value_v2(self):
        for cpus in ((80.0, 45.0, 30.0), (45.0, 45.0, 30.0), (99.0, 90.0, 30.0)):
            lv = POLICIES["last_value_v2"](seed=7, inflight_weight=1.0)
            choice, d_lv = lv.select(nodes(*cpus), 101.0, request=REQ)
            for target in ARM_NODE.values():
                fx = POLICIES["fixed"](seed=7, inflight_weight=1.0, fixed_node=target)
                chosen, d_fx = fx.select(nodes(*cpus), 101.0, request=REQ)
                self.assertEqual(chosen.name, target)
                self.assertEqual(d_fx.pop("_shadow"), choice.name)            # shadow = what LV would do
                self.assertEqual(d_fx, d_lv)                                 # identical cost computation

    def test_tie_break_draws_identical(self):
        a = POLICIES["last_value_v2"](seed=3)
        b = POLICIES["fixed"](seed=3, fixed_node="cloud-luffyub")
        for _ in range(50):                                              # exact ties every time: same RNG stream
            ns = [NodeView("x", us_per_point=1.0), NodeView("y", us_per_point=1.0)]
            for n in ns:
                n.last_cpu = 10.0
            ca, _ = a.select(ns, 0.0, request=REQ)
            ns2 = ns + [NodeView("cloud-luffyub", us_per_point=1000.0)]
            ns2[2].last_cpu = 10.0
            cb, d = b.select(ns2, 0.0, request=REQ)
            self.assertEqual(d["_shadow"], ca.name)

    def test_requires_existing_node(self):
        with self.assertRaises(ValueError):
            POLICIES["fixed"](seed=0)
        with self.assertRaises(ValueError):
            POLICIES["fixed"](seed=0, fixed_node="nope").select(nodes(), 101.0, request=REQ)


class TestMatrix(unittest.TestCase):
    def setUp(self):
        self.m = json.load(open(MATRIX))
        self.runs = campaign.expand(self.m)

    def test_sixteen_runs_arm_settings(self):
        self.assertEqual(len(self.runs), 16)
        for r in self.runs:
            if r["arm"] == "last_value_v2":
                self.assertEqual(r["policy"], "last_value_v2")
                self.assertNotIn("fixed_node", r)
            else:
                self.assertEqual((r["policy"], r["fixed_node"]), ("fixed", ARM_NODE[r["arm"]]))
            self.assertEqual(r["exo_seed"], int(r["block"][1:]))
            self.assertEqual((r["interval_s"], r["refresh"], r["rate"], r["demand"]), (30, "none", 1.0, "low"))

    def test_order_matches_aira_draft_and_is_williams(self):
        rows = list(csv.DictReader(open(DRAFT)))
        draft = [["S%s" % r["exo_seed"], r["arm"]] for r in sorted(rows, key=lambda r: (int(r["block"]),
                                                                                       int(r["order_in_block"])))]
        self.assertEqual(self.m["explicit_order"], draft)
        blocks = [[a for b, a in self.m["explicit_order"][i:i + 4]] for i in range(0, 16, 4)]
        for pos in range(4):
            self.assertEqual(len({blk[pos] for blk in blocks}), 4)          # each arm once per position
        trans = [(blk[i], blk[i + 1]) for blk in blocks for i in range(3)]
        self.assertEqual(len(trans), 12)
        self.assertEqual(len(set(trans)), 12)                               # each ordered transition once
        for r in rows:                                                      # draft settings = matrix settings
            self.assertEqual((int(r["T_s"]), r["probe_mode"], float(r["req_per_s"]), int(r["warmup_s"]),
                              int(r["duration_s"]), int(r["cooldown_s"])),
                             (30, "none", 1.0, 60, 300, 20))

    def test_controller_command_carries_fixed_node(self):
        inv = dict(controller_host="127.0.0.1", nodes=[
            dict(name=n, host="127.0.0.1", port=7100 + i, ncpu=1, us_per_point=1.0, rtt_ms=1.0)
            for i, n in enumerate(ARM_NODE.values())])
        import tempfile
        for r in self.runs[:4]:
            d = tempfile.mkdtemp()
            campaign.execute(r, inv, d, dry=True)
            plan = json.load(open(os.path.join(d, "plan.json")))
            ctl = dict(plan["plan"])["controller"]
            if r.get("fixed_node"):
                self.assertEqual(ctl[ctl.index("--fixed-node") + 1], r["fixed_node"])
            else:
                self.assertNotIn("--fixed-node", ctl)


class TestRegisteredTraces(unittest.TestCase):
    def test_registered_hashes_reproduce(self):
        reg = os.path.join(ROOT, "analysis/fixed-routes/registered")
        out = subprocess.check_output(["sha256sum", "-c", "SHA256SUMS"], cwd=reg, universal_newlines=True)
        self.assertEqual(out.count(": OK"), 16)


if __name__ == "__main__":
    unittest.main()
