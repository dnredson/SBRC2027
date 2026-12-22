"""Offline witnesses for 69ccdea and reference checks for a redesigned pilot.

Run from the repo root with python3 -m unittest experiments.continuum_v2.test_pcqs_review -v.
Legacy witnesses deliberately document the frozen version. Keep them apart from prospective tests.
"""
from bisect import bisect_left
import json
from pathlib import Path
import random
import unittest

from experiments.continuum_v2 import phys_pilot as old


def future_pairs(series, h, period):
    """Strictly future targets. No interpolation or duplicated samples."""
    if not h > 0 or not period > 0:
        raise ValueError("positive horizon and period required")
    ts = [t for t, _ in series]
    if any(a >= b for a, b in zip(ts, ts[1:])):
        raise ValueError("timestamps must increase")
    if h < period:
        return []
    pairs = []
    tol = min(h / 10, period / 5)
    for i, (t, x) in enumerate(series):
        j = bisect_left(ts, t + h, lo=i + 1)
        indices = [k for k in (j - 1, j) if i < k < len(ts)]
        if indices:
            k = min(indices, key=lambda a: abs(ts[a] - t - h))
            if abs(ts[k] - t - h) <= tol:
                pairs.append((x, series[k][1], ts[k] - t))
    return pairs


def matched_cost(rows, age, tol, fixed):
    """Illustration only. (sent, ready, complete costs J per site) in seconds and ms.

    Use the closest earlier timestamp regardless of its outcome. Require that all
    results were known at decision time. Never replace a late label with an older
    one. Score fixed and stale on common support. Do not silently hide exclusions.
    """
    if not 0 <= tol < age:
        raise ValueError("age must exceed nonnegative tolerance")
    ts = [t for t, _, _ in rows]
    if any(a >= b for a, b in zip(ts, ts[1:])):
        raise ValueError("timestamps must increase")
    sites = set(rows[0][2]) if rows else set()
    if rows and (fixed not in sites or any(set(r) != sites or ready < t
                                          for t, ready, r in rows)):
        raise ValueError("incomplete probe or invalid timestamp")
    out = dict(total=len(rows), unsupported=0, late=0, matched=[])
    for i, (t, _, r) in enumerate(rows):
        j = bisect_left(ts, t - age, hi=i)
        cand = [k for k in (j - 1, j) if 0 <= k < i]
        k = min(cand, key=lambda a: abs(t - ts[a] - age)) if cand else None
        if k is None or abs(t - ts[k] - age) > tol:
            out["unsupported"] += 1
        elif rows[k][1] > t:
            out["late"] += 1
        else:
            prior = rows[k][2]
            winner = min(sorted(prior), key=prior.get)
            out["matched"].append((t - ts[k], r[winner], r[fixed], min(r.values())))
    return out


def series(period):
    rng = random.Random(42)
    return [(i * period, rng.randrange(6)) for i in range(int(300 / period))]


def probes():
    return [(2. * k, {"A": 150 if k % 2 else 50, "B": 50 if k % 2 else 150}) for k in range(150)]


class FrozenWitnesses(unittest.TestCase):
    def test_plan_and_seeds(self):
        root = Path(__file__).resolve().parents[2]
        p = json.loads((root / "configs/continuum_v2/phys_pilot.plan.json").read_text())
        self.assertEqual(old.make_plan(), p)
        s = [r for r in p["runs"] if r["block"] == "S"]
        self.assertEqual(len(s), 6)
        self.assertEqual(len({r["seed"] for r in s}), 6)
        self.assertEqual({r["probe_interval_s"] for r in s}, {2.0})

    def test_self_pairs(self):
        for period, horizons in [(1., (.1, .25, .5)), (.25, (.1,))]:
            q = series(period)
            for h in horizons:
                self.assertEqual(old._pairs_at_horizon(q, h, period / 2), [(v, v) for t, v in q])
                self.assertEqual(old.predictability(q)[str(h)]["r2_persistence"], 1.)

    def test_alias_and_sign(self):
        a = old.switching(probes(), 1000)
        self.assertEqual(a["gain"], 50)
        self.assertEqual(a["O_INST"] - a["CONST"], -50)
        for h in (.25, .5, 1., 2.):
            self.assertEqual(a["stale_winner"][str(h)], 150.)


class ReferenceChecks(unittest.TestCase):
    def test_insufficient_resolution(self):
        for h in (.1, .25, .5):
            self.assertEqual(future_pairs(series(1), h, 1), [])
        self.assertEqual(future_pairs(series(.25), .1, .25), [])

    def test_future_and_gap(self):
        self.assertEqual(future_pairs([(0, 1), (.25, 2), (.75, 9)], .25, .25), [(1, 2, .25)])
        self.assertEqual(len(future_pairs(series(.25), .5, .25)), 1198)

    def test_no_point_five_second_evidence(self):
        rows = [(t, t + .15, r) for t, r in probes()]
        self.assertEqual(matched_cost(rows, .5, .025, "A")["unsupported"], 150)
        self.assertEqual(len(matched_cost(rows, 2, .025, "A")["matched"]), 149)

    def test_readiness_and_common_support(self):
        rows = [(0, .6, dict(A=5, B=1)), (.5, .8, dict(A=9, B=4)), (1., 1.2, dict(A=5, B=8))]
        self.assertEqual(matched_cost(rows, .5, .025, "A"),
                         dict(total=3, unsupported=1, late=1, matched=[(.5, 8, 5, 5)]))

    def test_bad_inputs(self):
        with self.assertRaises(ValueError):
            future_pairs([(0, 2), (0, 3)], 1, 1)
        with self.assertRaises(ValueError):
            matched_cost([(0, .1, dict(A=1)), (.5, .6, dict(B=5))], .5, .01, "A")


if __name__ == "__main__":
    unittest.main()
