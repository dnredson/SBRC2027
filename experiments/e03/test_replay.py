"""Check the causal boundary and origin alignment on a deterministic trace."""
import unittest

import numpy as np

from build_dataset import HISTORY, replay, summarize


class ReplayTest(unittest.TestCase):
    def test_future_mutation_changes_labels_but_not_historical_features(self):
        t = np.arange(.25, 100.25, .25)
        u = 40 + np.sin(t)
        changed = u.copy()
        changed[t > 65] += 10
        original = dict(replay(t, u, 101, "stable", 5, 0))
        altered = dict(replay(t, changed, 101, "stable", 5, 0))
        for key, frame in original.items():
            other = altered[key]
            mask = (frame["decision_s"] > 65) & (frame["decision_s"] < 70)
            self.assertTrue(mask.any())
            self.assertTrue(np.all(frame["observation_s"][mask] == 65))
            for field in (*HISTORY, "age_s", "last_cpu"):
                np.testing.assert_equal(frame[field][mask], other[field][mask])
            self.assertTrue(np.all(other["target"][mask] > frame["target"][mask]))
            np.testing.assert_equal(frame["observation_row"], other["observation_row"])

    def test_history_excludes_current_observation_and_unreceived_samples(self):
        t = np.arange(1., 8.)
        u = np.array([1., 2., 3., 4., 5., 6., 100.])
        features = summarize(t, u, np.array([2, 4, 6]), 6, 10)
        self.assertEqual(features[0], 4)
        self.assertEqual(features[2], 2)
        self.assertEqual(features[3], 1)
        self.assertEqual(features[4], 95)
        self.assertTrue(np.isnan(features[5]))


if __name__ == "__main__":
    unittest.main()
