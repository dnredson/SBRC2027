"""Synthetic fixtures only (no hardware): planning criterion, figures, supervisor window parsing."""
import json
import os
from pathlib import Path
import tempfile
import unittest

from experiments.medium_routes import criterion as cr
from experiments.medium_routes import plots
from experiments.medium_routes import screen as sc
from experiments.medium_routes import supervise as sv
from experiments.medium_routes.test_screen import simulate

N = cr.NODES


def m(means, n=100):
    return dict(n=n, mean_ms=dict(zip(N, means)), wins={}, margin_ms=max(3.0, .05 * min(means)), ties=0,
                fixed_best_ms=min(means), hindsight_ms=min(means), G_ms=0.0)


def summary(blocks, failures=0, overlaps=0):
    paired, routes = {}, {}
    for i, (G, low, high) in enumerate(blocks):
        b = "S%d" % i
        allm = m([(x + y) / 2 for x, y in zip(low, high or low)], 200)
        allm["G_ms"] = G
        paired[b] = dict(all=allm, low=m(low) if low else None, high=m(high) if high else None)
        routes[b] = {n: dict(failures=failures if (i == 0 and n == N[0]) else 0, overlaps=overlaps if i == 0 else 0,
                             mean_ms=50.0, p95_ms=60.0, service_ms=30.0, queue_and_startup_ms=1.0) for n in N}
    return dict(paired=paired, routes=routes, blocks=len(blocks))


CROSS = (6.0, (90, 300, 95), (110, 320, 96))     # Pi wins low, cloud wins high, G 6 > 4.5 ms (5% of ~95)
DOM = (0.5, (80, 300, 95), (85, 320, 96))        # Pi wins both


class Criterion(unittest.TestCase):
    def test_met(self):
        r = cr.evaluate(summary([CROSS] * 4 + [DOM] * 2))
        self.assertTrue(r['recommend_new_calibration'])
        self.assertEqual(r['best_pair'], 'mist-ros->cloud-luffyub')
        self.assertEqual(r['best_pair_blocks'], 4)

    def test_three_blocks_not_enough(self):
        self.assertFalse(cr.evaluate(summary([CROSS] * 3 + [DOM] * 3))['recommend_new_calibration'])

    def test_change_without_gain(self):
        small = (1.0,) + CROSS[1:]
        self.assertFalse(cr.evaluate(summary([small] * 6))['recommend_new_calibration'])

    def test_opposite_pairs_do_not_pool(self):
        rev = (6.0, CROSS[2], CROSS[1])
        r = cr.evaluate(summary([CROSS] * 3 + [rev] * 3))
        self.assertFalse(r['recommend_new_calibration'])
        self.assertEqual(r['best_pair_blocks'], 3)

    def test_failure_or_overlap_blocks(self):
        self.assertFalse(cr.evaluate(summary([CROSS] * 6, failures=1))['recommend_new_calibration'])
        self.assertFalse(cr.evaluate(summary([CROSS] * 6, overlaps=1))['recommend_new_calibration'])

    def test_tie_and_missing_regime(self):
        tie = (6.0, (90, 300, 90), (110, 320, 96))
        miss = (6.0, (90, 300, 95), None)
        r = cr.evaluate(summary([tie, miss] + [DOM] * 4))
        self.assertIn('low', r['blocks']['S0']['no_unique_winner'])
        self.assertTrue(r['blocks']['S1']['missing_regime'])
        self.assertFalse(r['recommend_new_calibration'])


class FiguresAndSupervisor(unittest.TestCase):
    def test_figures_and_window_on_simulated_smoke(self):
        order, blocks, _ = sc.traces(True)
        with tempfile.TemporaryDirectory() as tmp:
            simulate(Path(tmp), order, blocks)
            s = json.loads(json.dumps(sc.analyze(Path(tmp), order, blocks)))
            out = os.path.join(tmp, 'fig')
            os.makedirs(out)
            for f in (plots.fig_latency, plots.fig_gain, plots.fig_regime, plots.fig_service_queue):
                f(s, out)
            self.assertEqual(len(os.listdir(out)), 8)
            self.assertIsNone(sv.current_window(tmp))          # every simulated run is DONE
            (Path(tmp) / order[1]['run_id'] / 'DONE').unlink()
            w = sv.current_window(tmp)
            self.assertEqual((w[0], w[1]), (order[1]['run_id'], order[1]['fixed_node']))
            self.assertAlmostEqual(w[3] - w[2], order[1]['duration_s'])


if __name__ == '__main__':
    unittest.main()
