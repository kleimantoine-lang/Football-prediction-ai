import unittest

from scripts.backtest_goal_model_validation import (
    WEIGHTS, actual_markets, blend_lambdas, metric_means, new_metrics,
    add_metrics, selection_score,
)


class GoalModelValidationTests(unittest.TestCase):
    def test_weight_grid(self):
        self.assertEqual(WEIGHTS, tuple(i / 20 for i in range(11)))

    def test_blend_endpoints(self):
        model = {"lambda_home": 2.0, "lambda_away": 0.8}
        league = {"home": 1.5, "away": 1.1}
        self.assertEqual(blend_lambdas(model, league, 0), (1.5, 1.1))
        self.assertEqual(blend_lambdas(model, league, 1), (2.0, 0.8))

    def test_invalid_weight(self):
        with self.assertRaises(ValueError):
            blend_lambdas({"lambda_home": 1, "lambda_away": 1},
                          {"home": 1, "away": 1}, 1.1)

    def test_goal_markets_only(self):
        self.assertEqual(
            actual_markets(2, 1),
            {"over_1.5": 1, "over_2.5": 1, "over_3.5": 0, "btts": 1},
        )

    def test_metrics_and_selection_score(self):
        store = new_metrics()
        probabilities = {m: 0.7 for m in ("over_1.5", "over_2.5", "over_3.5", "btts")}
        actual = {m: 1 for m in probabilities}
        add_metrics(store, probabilities, actual)
        means = metric_means(store)
        self.assertEqual(means["over_2.5"]["n"], 1)
        self.assertAlmostEqual(means["over_2.5"]["brier"], 0.09)
        self.assertAlmostEqual(selection_score(means)[0], 0.09)


if __name__ == "__main__":
    unittest.main()
