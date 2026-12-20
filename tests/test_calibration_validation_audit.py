import unittest
from unittest.mock import patch

import numpy as np

from scripts.analyze_calibration_validation import (
    actual_outcomes,
    bootstrap_matrix_ci,
    bootstrap_mean_ci,
    reliability_curve,
    score_probabilities,
    summarize_group,
)


class CalibrationValidationAuditTests(unittest.TestCase):
    def test_actual_outcomes_for_all_markets(self):
        self.assertEqual(
            actual_outcomes(2, 1),
            {"over_1.5": 1, "over_2.5": 1, "over_3.5": 0, "btts": 1},
        )
        self.assertEqual(
            actual_outcomes(1, 0),
            {"over_1.5": 0, "over_2.5": 0, "over_3.5": 0, "btts": 0},
        )

    def test_score_probabilities(self):
        result = score_probabilities([0.8, 0.2], [1, 0])
        self.assertEqual(result["n"], 2)
        self.assertAlmostEqual(result["brier"], 0.04, places=12)
        self.assertLess(result["log_loss"], 0.23)

    def test_reliability_curve_reports_bins_and_calibration_errors(self):
        curve = reliability_curve([0.05, 0.15, 0.85, 0.95], [0, 0, 1, 1], bins=10)
        self.assertEqual(curve["n"], 4)
        self.assertAlmostEqual(curve["ece"], 0.10, places=12)
        self.assertAlmostEqual(curve["mce"], 0.15, places=12)
        self.assertEqual(sum(row["n"] for row in curve["bins"]), 4)

    def test_bootstrap_detects_consistent_positive_gain(self):
        differences = np.asarray([0.10, 0.12, 0.08, 0.11, 0.09])
        result = bootstrap_mean_ci(
            differences, np.random.default_rng(42), replicates=500, batch_size=50
        )
        self.assertGreater(result["mean"], 0)
        self.assertGreater(result["ci_low"], 0)
        self.assertFalse(result["identical"])

    def test_matrix_bootstrap_returns_one_interval_per_market(self):
        differences = np.asarray([
            [0.10, 0.05, 0.03, 0.02],
            [0.12, 0.06, 0.04, 0.03],
            [0.08, 0.04, 0.02, 0.01],
        ])
        results = bootstrap_matrix_ci(
            differences, np.random.default_rng(7), replicates=200, batch_size=25
        )
        self.assertEqual(len(results), 4)
        self.assertTrue(all(result["ci_low"] > 0 for result in results))

    def test_bootstrap_identical_models_have_zero_interval(self):
        result = bootstrap_mean_ci(
            np.zeros(5), np.random.default_rng(42), replicates=100
        )
        self.assertTrue(result["identical"])
        self.assertEqual(result["ci_low"], 0.0)
        self.assertEqual(result["ci_high"], 0.0)
        self.assertIsNone(result["replicates_positive"])

    def test_summarize_group_uses_raw_and_active_record_keys(self):
        markets = ("over_1.5", "over_2.5", "over_3.5", "btts")
        records = [
            {
                "raw": {market: 0.60 for market in markets},
                "active": {market: 0.70 for market in markets},
                "outcomes": {market: 1 for market in markets},
            },
            {
                "raw": {market: 0.40 for market in markets},
                "active": {market: 0.30 for market in markets},
                "outcomes": {market: 0 for market in markets},
            },
        ]
        intervals = [
            {
                "n": 2, "mean": 0.0, "ci_low": 0.0, "ci_high": 0.0,
                "replicates_positive": 0.5, "identical": False,
                "insufficient": False,
            }
            for _ in markets
        ]
        with patch(
            "scripts.analyze_calibration_validation.bootstrap_matrix_ci",
            side_effect=[intervals, intervals],
        ):
            result = summarize_group(records, np.random.default_rng(42))

        self.assertEqual(result["n_matches"], 2)
        self.assertEqual(set(result["markets"]), set(markets))
        for market in markets:
            self.assertAlmostEqual(result["markets"][market]["Brut"]["brier"], 0.16)
            self.assertAlmostEqual(result["markets"][market]["Actif"]["brier"], 0.09)

    def test_invalid_probability_is_rejected(self):
        with self.assertRaises(ValueError):
            score_probabilities([1.2], [1])


if __name__ == "__main__":
    unittest.main()
