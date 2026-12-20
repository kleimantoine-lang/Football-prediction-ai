import math
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.statistics import calibrated_prediction as prediction


class SimplePoissonPredictionTests(unittest.TestCase):
    def test_match_outcomes_sum_to_one(self):
        probabilities = prediction.calculate_market_probabilities(1.45, 0.95)
        outcomes = (
            probabilities["home_win"]
            + probabilities["draw"]
            + probabilities["away_win"]
        )
        self.assertAlmostEqual(outcomes, 1.0, places=12)

    def test_symmetric_match_has_symmetric_win_probabilities(self):
        probabilities = prediction.calculate_market_probabilities(1.2, 1.2)
        self.assertAlmostEqual(
            probabilities["home_win"],
            probabilities["away_win"],
            places=12,
        )

    def test_market_probabilities_are_bounded_and_over_lines_decrease(self):
        probabilities = prediction.calculate_market_probabilities(1.6, 1.1)
        for value in probabilities.values():
            self.assertTrue(math.isfinite(value))
            self.assertGreaterEqual(value, 0.0)
            self.assertLessEqual(value, 1.0)

        self.assertGreaterEqual(probabilities["over_1.5"], probabilities["over_2.5"])
        self.assertGreaterEqual(probabilities["over_2.5"], probabilities["over_3.5"])

    def test_top_five_scores_are_sorted_and_valid(self):
        scores = prediction.calculate_score_probabilities(1.4, 0.9)
        self.assertEqual(len(scores[:5]), 5)
        self.assertEqual(scores[:5], sorted(scores[:5], key=lambda item: item[2], reverse=True))
        for home_goals, away_goals, probability in scores[:5]:
            self.assertGreaterEqual(home_goals, 0)
            self.assertGreaterEqual(away_goals, 0)
            self.assertGreater(probability, 0.0)
            self.assertLessEqual(probability, 1.0)

    def test_missing_calibrator_registry_does_not_disable_prediction(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(prediction, "CALIBRATOR_DIR", Path(directory)):
                registry = prediction.load_calibrators()

        self.assertEqual(registry.calibrators, {})
        self.assertAlmostEqual(registry.predict("League", "over_2.5", 0.42), 0.42)


if __name__ == "__main__":
    unittest.main()
