import unittest
from scripts.backtest_goal_model_market_weights import (
    MARKETS, WEIGHTS, actual_markets, blend_lambdas, new_metrics,
    add_metrics, select_market_weights, season_label,
)

class GoalModelMarketWeightTests(unittest.TestCase):
    def test_weight_grid(self):
        self.assertEqual(WEIGHTS, tuple(i / 20 for i in range(11)))

    def test_blend_endpoints(self):
        p = {"lambda_home": 2.0, "lambda_away": 0.8}
        league = {"home": 1.5, "away": 1.1}
        self.assertEqual(blend_lambdas(p, league, 0), (1.5, 1.1))
        self.assertEqual(blend_lambdas(p, league, 1), (2.0, 0.8))

    def test_invalid_weight(self):
        with self.assertRaises(ValueError):
            blend_lambdas({"lambda_home": 1, "lambda_away": 1},
                          {"home": 1, "away": 1}, 1.1)

    def test_only_goal_markets(self):
        self.assertEqual(actual_markets(2, 1),
                         {"over_1.5": 1, "over_2.5": 1, "over_3.5": 0, "btts": 1})

    def test_independent_selection(self):
        data = {w: new_metrics() for w in WEIGHTS}
        actual = {m: 1 for m in MARKETS}
        targets = (0.10, 0.20, 0.30, 0.40)
        for w in WEIGHTS:
            probs = {m: max(0.01, 1-abs(w-target))
                     for m, target in zip(MARKETS, targets)}
            add_metrics(data[w], probs, actual)
        self.assertEqual(select_market_weights(data),
                         dict(zip(MARKETS, targets)))

    def test_season_label(self):
        from datetime import date
        self.assertEqual(season_label(date(2025, 8, 10)), "2025-26")
        self.assertEqual(season_label(date(2026, 2, 1)), "2025-26")
        self.assertEqual(season_label(date(2026, 7, 1)), "2026-27")

    def test_empty_data_raises(self):
        with self.assertRaises(ValueError):
            select_market_weights({w: new_metrics() for w in WEIGHTS})

if __name__ == "__main__":
    unittest.main()
