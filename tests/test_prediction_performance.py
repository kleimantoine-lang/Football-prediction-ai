"""Unit tests for manual goal-market performance calculations."""
import unittest

from src.statistics.prediction_performance import (
    calculate_market_outcomes,
    select_markets,
)


class PredictionPerformanceTests(unittest.TestCase):
    def test_market_outcomes_for_three_two(self):
        self.assertEqual(
            calculate_market_outcomes(3, 2),
            {"over_1.5": 1, "over_2.5": 1, "over_3.5": 1, "btts": 1},
        )

    def test_market_outcomes_for_one_zero(self):
        self.assertEqual(
            calculate_market_outcomes(1, 0),
            {"over_1.5": 0, "over_2.5": 0, "over_3.5": 0, "btts": 0},
        )

    def test_thresholds_are_inclusive_and_independent(self):
        selected = select_markets({
            "over_1.5": 0.80,
            "over_2.5": 0.699,
            "over_3.5": 0.55,
            "btts": 0.70,
        })
        self.assertEqual(
            selected,
            {
                "over_1.5": True,
                "over_2.5": False,
                "over_3.5": True,
                "btts": True,
            },
        )

    def test_negative_score_is_rejected(self):
        with self.assertRaises(ValueError):
            calculate_market_outcomes(-1, 0)


if __name__ == "__main__":
    unittest.main()
