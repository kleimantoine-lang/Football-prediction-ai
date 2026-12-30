import unittest

from src.statistics.performance_metrics import calculate_market_metrics


class PerformanceMetricsTests(unittest.TestCase):
    def test_high_confidence_correct_forecasts_have_low_error(self):
        rows = [
            {
                "calibrated_probabilities_json": {"over_1.5": 0.99},
                "outcomes_json": {"over_1.5": 1},
            },
            {
                "calibrated_probabilities_json": {"over_1.5": 0.01},
                "outcomes_json": {"over_1.5": 0},
            },
        ]
        metrics = calculate_market_metrics(rows, "over_1.5")
        self.assertEqual(metrics["count"], 2)
        self.assertEqual(metrics["hits"], 2)
        self.assertEqual(metrics["hit_rate"], 1.0)
        self.assertAlmostEqual(metrics["brier"], 0.0001)
        self.assertGreater(metrics["log_loss"], 0.0)

    def test_falls_back_to_raw_probabilities(self):
        rows = [{
            "raw_probabilities_json": '{"btts": 0.8}',
            "calibrated_probabilities_json": None,
            "outcomes_json": '{"btts": 1}',
        }]
        metrics = calculate_market_metrics(rows, "btts")
        self.assertEqual(metrics["count"], 1)
        self.assertEqual(metrics["hit_rate"], 1.0)

    def test_ignores_missing_or_invalid_market_values(self):
        rows = [
            {"calibrated_probabilities_json": {}, "outcomes_json": {}},
            {
                "calibrated_probabilities_json": {"over_2.5": 1.2},
                "outcomes_json": {"over_2.5": 1},
            },
        ]
        metrics = calculate_market_metrics(rows, "over_2.5")
        self.assertEqual(metrics["count"], 0)
        self.assertIsNone(metrics["brier"])
        self.assertIsNone(metrics["log_loss"])

    def test_unknown_market_is_rejected(self):
        with self.assertRaises(ValueError):
            calculate_market_metrics([], "cards")


if __name__ == "__main__":
    unittest.main()
