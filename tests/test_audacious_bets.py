import math
import unittest
from types import SimpleNamespace

from src.statistics.audacious_bets import (
    build_goal_proposals,
    calculate_value_metrics,
    compare_bookmaker_prices,
    extract_recorded_prices,
    keep_only_calibrated_probabilities,
    market_data_is_publishable,
)


class AudaciousBetSafetyTests(unittest.TestCase):
    def test_only_real_recorded_decimal_odds_are_returned(self):
        rows = [
            (1, "2026-12-13", "League", "A", "B",
             '{"over_2.5":0.55}', '{"Winamax":{"over_2.5":2.4,"btts":1}}'),
            (2, "2026-12-14", "League", "C", "D",
             "{}", '{"Betclic":{"over_1.5":"3.1","unknown":"bad"}}'),
        ]
        result = extract_recorded_prices(rows)
        self.assertEqual([item["Cote"] for item in result], [3.1, 2.4])
        self.assertEqual(result[0]["Bookmaker"], "Betclic")

    def test_no_prices_means_no_fabricated_picks(self):
        self.assertEqual(extract_recorded_prices([]), [])

    def test_flat_legacy_odds_are_not_misread_as_bookmaker_prices(self):
        rows = [(1, "2026-12-13", "League", "A", "B", "{}", '{"over_2.5":2.2}')]
        self.assertEqual(extract_recorded_prices(rows), [])

    def test_goal_proposals_are_built_for_selected_match_probabilities(self):
        result = build_goal_proposals({
            "over_3.5": 0.21, "over_2.5": 0.46, "btts": 0.51
        })
        self.assertEqual(
            [item["market"] for item in result],
            ["over_3.5", "over_2.5", "btts"],
        )
        self.assertEqual(result[0]["risk"], "Très élevé")
        self.assertAlmostEqual(result[0]["fair_odds"], 1 / 0.21)
        self.assertAlmostEqual(result[0]["loss_probability"], 0.79)

    def test_goal_proposals_sort_lowest_probability_first(self):
        result = build_goal_proposals({
            "over_1.5": 0.72,
            "over_2.5": 0.48,
            "over_3.5": 0.22,
            "btts": 0.53,
        })
        self.assertEqual(
            [item["market"] for item in result],
            ["over_3.5", "over_2.5", "btts", "over_1.5"],
        )
        self.assertGreater(result[0]["fair_odds"], result[-1]["fair_odds"])

    def test_invalid_or_missing_probabilities_are_not_proposed(self):
        result = build_goal_proposals({
            "over_3.5": None, "over_2.5": "bad", "btts": 1.2,
            "over_1.5": float("nan"),
        })
        self.assertEqual(result, [])
        self.assertEqual(build_goal_proposals(None), [])

    def test_only_fitted_competition_calibrators_are_kept(self):
        registry = SimpleNamespace(calibrators={
            ("League", "over_2.5"): SimpleNamespace(is_fitted=True),
            ("League", "btts"): SimpleNamespace(is_fitted=False),
            ("Other", "over_1.5"): SimpleNamespace(is_fitted=True),
        })
        result = keep_only_calibrated_probabilities(
            {"over_2.5": 0.5, "btts": 0.6, "over_1.5": 0.7},
            registry,
            "League",
        )
        self.assertEqual(result, {"over_2.5": 0.5})

    def test_value_metrics_calculate_fair_odds_edge_and_expected_value(self):
        result = calculate_value_metrics(0.40, 3.0)
        self.assertAlmostEqual(result["fair_odds"], 2.5)
        self.assertAlmostEqual(result["implied_probability"], 1 / 3)
        self.assertAlmostEqual(result["probability_edge"], 0.40 - 1 / 3)
        self.assertAlmostEqual(result["expected_value"], 0.20)
        self.assertEqual(result["value_label"], "EV positive (théorique)")

    def test_value_metrics_can_be_negative(self):
        result = calculate_value_metrics(0.40, 2.0)
        self.assertAlmostEqual(result["expected_value"], -0.20)
        self.assertEqual(result["value_label"], "EV négative")

    def test_value_metrics_reject_invalid_probability_or_odds(self):
        for probability, odds in [
            (0, 2.0), (1, 2.0), (float("nan"), 2.0),
            (0.5, 1.0), (0.5, float("inf")), ("bad", 2.0),
        ]:
            with self.subTest(probability=probability, odds=odds):
                with self.assertRaises(ValueError):
                    calculate_value_metrics(probability, odds)

    def test_bookmaker_comparison_uses_only_entered_prices_and_selects_best(self):
        result = compare_bookmaker_prices(
            0.40,
            {"Winamax": 2.8, "Betclic": 3.1, "Unknown": None},
        )
        self.assertEqual(result["best_bookmaker"], "Betclic")
        self.assertEqual(result["best_price"], 3.1)
        self.assertEqual(set(result["bookmakers"]), {"Winamax", "Betclic"})

    def test_no_bookmaker_prices_returns_no_comparison(self):
        self.assertEqual(
            compare_bookmaker_prices(0.5, {"Winamax": None, "Betclic": 0}),
            {"bookmakers": {}, "best_bookmaker": None, "best_price": None},
        )

    def test_match_markets_require_match_level_data(self):
        result = market_data_is_publishable(
            match_level_fields=[],
            player_level_fields=["total_shots", "shots_on_target"],
            player_field_coverage={
                "total_shots": {"known": 2877, "unknown": 4795},
                "shots_on_target": {"known": 1658, "unknown": 6014},
            },
        )
        self.assertFalse(result["cards"])
        self.assertFalse(result["shots"])
        self.assertFalse(result["player_shots_diagnostic"]["total_shots"]["complete"])
        self.assertFalse(result["player_shots_diagnostic"]["shots_on_target"]["complete"])

    def test_match_markets_enable_only_with_explicit_match_columns(self):
        result = market_data_is_publishable(
            match_level_fields=["home_yellow_cards", "away_total_shots"],
            player_level_fields=[],
        )
        self.assertTrue(result["cards"])
        self.assertTrue(result["shots"])

    def test_null_player_shot_values_are_not_treated_as_zero(self):
        result = market_data_is_publishable(
            match_level_fields=[],
            player_level_fields=["total_shots"],
            player_field_coverage={"total_shots": {"known": 10, "unknown": 3}},
        )
        self.assertEqual(
            result["player_shots_diagnostic"]["total_shots"],
            {"known": 10, "unknown": 3, "complete": False},
        )


if __name__ == "__main__":
    unittest.main()
