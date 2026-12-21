#!/usr/bin/env python3
"""Exhaustive tests for experiments/e06b/decision_v2.py (all 2^5 criterion combinations)."""
import copy
import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import decision_v2 as D  # noqa: E402

ROOT = HERE.parents[1]
SUMMARY = ROOT / "analysis" / "e06b" / "confirmatory_summary.json"
RANK = {"excluded": 0, "secondary": 1, "primary": 2}
TE_B_STRATS = ("unc_te_b", "cpu_unc_te_b")


class AllCombinations(unittest.TestCase):
    def setUp(self):
        self.combos = list(D.all_combinations())

    def test_count_and_valid_output(self):
        self.assertEqual(len(self.combos), 32)
        for c in self.combos:
            r = D.decide(c)
            for k in ("last_value", "ewma", "cpu_gb", "unc_te_b", "cpu_unc_te_b", "unc_te_a"):
                self.assertIn(r["roles"][k], RANK)
            for k in ("last_value", "ewma", "cpu_gb"):
                self.assertEqual(r["roles"][k], "primary")

    def test_no_cross_promotion_te_a_to_te_b(self):
        """TE-B strategies/claims never depend on TE-A's criteria."""
        for c in self.combos:
            base = D.decide(c)
            for flip in ("P1b_te_a", "P2_te_a"):
                c2 = dict(c, **{flip: not c[flip]})
                r2 = D.decide(c2)
                if base["stop_estimator_integration"] == r2["stop_estimator_integration"]:
                    for s in TE_B_STRATS:
                        self.assertEqual(base["roles"][s], r2["roles"][s], (c, flip, s))
                self.assertEqual(base["claims"]["te_b"], r2["claims"]["te_b"], (c, flip))

    def test_te_a_alone_never_makes_te_b_primary(self):
        for c in self.combos:
            if not c["P1b_te_b"]:
                r = D.decide(c)
                self.assertNotEqual(r["roles"]["unc_te_b"], "primary", c)
                self.assertNotEqual(r["roles"]["cpu_unc_te_b"], "primary", c)

    def test_no_cross_promotion_te_b_to_te_a(self):
        for c in self.combos:
            if not c["P1b_te_a"]:
                self.assertNotEqual(D.decide(c)["roles"]["unc_te_a"], "primary", c)
            self.assertEqual(D.decide(c)["claims"]["te_a"]["decision_utility_vs_last_value"], c["P1b_te_a"])

    def test_monotone(self):
        """Passing an additional criterion never demotes a strategy."""
        for c in self.combos:
            r = D.decide(c)
            for k in D.CRITERIA:
                if c[k]:
                    continue
                r2 = D.decide(dict(c, **{k: True}))
                for s, role in r["roles"].items():
                    self.assertGreaterEqual(RANK[r2["roles"][s]], RANK[role], (c, k, s))

    def test_literal_rows_where_unaffected(self):
        """Where the frozen protocol is unambiguous and TE-B carries (b), v2 reproduces the table."""
        for c in self.combos:
            r, lit = D.decide(c), D.literal_protocol(c)
            if lit["P1"] and c["P1b_te_b"]:                       # rows 1 and 2
                self.assertEqual(r["roles"]["unc_te_b"], "primary", c)
                self.assertEqual(r["roles"]["cpu_unc_te_b"], "primary", c)
            if not lit["P1"] and lit["P2"] and not lit["only_b_exception"]:   # row 3
                self.assertEqual(r["roles"]["unc_te_b"], "secondary", c)
                self.assertEqual(r["roles"]["cpu_unc_te_b"], "secondary", c)
            if not lit["P1b"] and not lit["P2"]:                # row 4
                self.assertTrue(r["stop_estimator_integration"], c)
                for s in ("unc_te_b", "cpu_unc_te_b", "unc_te_a"):
                    self.assertEqual(r["roles"][s], "excluded", c)
            if lit["only_b_exception"] and c["P1b_te_b"]:        # exception, carried by TE-B
                self.assertEqual(r["roles"]["unc_te_b"], "primary", c)
                self.assertEqual(r["roles"]["cpu_unc_te_b"], "secondary", c)

    def test_flagged_cases(self):
        only_te_a = dict(P1a=True, P1b_te_b=False, P1b_te_a=True, P2_te_b=True, P2_te_a=True)
        r = D.decide(only_te_a)
        self.assertTrue(D.literal_protocol(only_te_a)["P1"])         # literal protocol: P1 pass
        self.assertEqual(r["roles"]["unc_te_b"], "secondary")       # v2: not promoted
        self.assertEqual(r["roles"]["cpu_unc_te_b"], "secondary")
        self.assertEqual(r["roles"]["unc_te_a"], "primary")
        self.assertTrue(any("only by TE-A" in n for n in r["resolution_notes"]))
        amb = dict(P1a=False, P1b_te_b=True, P1b_te_a=False, P2_te_b=False, P2_te_a=False)
        self.assertTrue(any("ambiguity" in n for n in D.decide(amb)["resolution_notes"]))


class PublishedSummary(unittest.TestCase):
    def setUp(self):
        self.s = json.loads(SUMMARY.read_text())

    def test_observed_outcome(self):
        c = D.criteria_from_summary(self.s)
        self.assertEqual(c, dict(P1a=False, P1b_te_b=False, P1b_te_a=False, P2_te_b=True, P2_te_a=True))
        r = D.decide(c)
        self.assertEqual(r["literal_table_row"], "P1 fail, P2 pass")
        self.assertEqual(r["roles"]["unc_te_b"], "secondary")
        self.assertEqual(r["roles"]["cpu_unc_te_b"], "secondary")
        self.assertEqual(r["resolution_notes"], [])

    def test_criteria_match_frozen_flags(self):
        c = D.criteria_from_summary(self.s)
        lit = D.literal_protocol(c)
        self.assertEqual(lit["P1a"], self.s["P1"]["P1a_pass"])
        self.assertEqual(lit["P1b"], self.s["P1"]["P1b_pass"])
        self.assertEqual(lit["P1"], self.s["P1"]["P1_pass"])
        self.assertEqual(lit["P2"], self.s["P2"]["P2_pass"])
        self.assertEqual(c["P2_te_a"], self.s["P2"]["te_a"]["pass"])

    def test_criteria_extraction_on_synthetic_summary(self):
        s = copy.deepcopy(self.s)
        b = s["P1"]["b_unc_te_a_vs_last_value"]
        for T in ("15", "30"):
            b["by_interval"][T]["point"] = 0.25
        b["holm_p"] = 0.01
        self.assertTrue(D.criteria_from_summary(s)["P1b_te_a"])
        self.assertFalse(D.criteria_from_summary(s)["P1b_te_b"])
        b["by_interval"]["30"]["point"] = 0.19                      # margin missed at one interval
        self.assertFalse(D.criteria_from_summary(s)["P1b_te_a"])
        s["P2"]["te_b"]["blocks_better"] = 9
        self.assertFalse(D.criteria_from_summary(s)["P2_te_b"])


if __name__ == "__main__":
    unittest.main()
