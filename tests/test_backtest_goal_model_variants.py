"""Unit tests for goal-model backtest variant helpers."""
import unittest

from scripts.backtest_goal_model_variants import add_result, blend_lambdas, log_loss, new_store, outcomes_for


class GoalModelVariantTests(unittest.TestCase):
    def test_blend_50(self):
        result = blend_lambdas(
            {"lambda_home": 2.0, "lambda_away": 1.0},
            {"home": 1.5, "away": 1.2},
            0.5,
        )
        self.assertAlmostEqual(result["home"], 1.75)
        self.assertAlmostEqual(result["away"], 1.1)

    def test_blend_zero_is_baseline(self):
        result = blend_lambdas(
            {"lambda_home": 3.0, "lambda_away": 0.5},
            {"home": 1.4, "away": 1.1},
            0.0,
        )
        self.assertEqual(result, {"home": 1.4, "away": 1.1})

    def test_blend_one_is_team_model(self):
        result = blend_lambdas(
            {"lambda_home": 2.1, "lambda_away": 0.9},
            {"home": 1.4, "away": 1.1},
            1.0,
        )
        self.assertEqual(result, {"home": 2.1, "away": 0.9})

    def test_invalid_weight(self):
        with self.assertRaises(ValueError):
            blend_lambdas({"lambda_home": 2.0, "lambda_away": 1.0}, {"home": 1.4, "away": 1.1}, 1.1)

    def test_goal_markets_only(self):
        self.assertEqual(
            outcomes_for(2, 1),
            {"over_1.5": 1, "over_2.5": 1, "over_3.5": 0, "btts": 1},
        )

    def test_metrics(self):
        store = new_store()
        add_result(store, "over_2.5", 0.7, 1)
        self.assertEqual(store["over_2.5"]["n"], 1)
        self.assertAlmostEqual(store["over_2.5"]["brier"], 0.09)
        self.assertAlmostEqual(store["over_2.5"]["logloss"], log_loss(0.7, 1))


if __name__ == "__main__":
    unittest.main()
