import unittest

from src.statistics.audacious_bets import build_goal_proposals, extract_recorded_prices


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

    def test_goal_proposals_include_all_available_calibrated_lines_and_sort_riskiest_first(self):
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
            "over_3.5": None, "over_2.5": "bad", "btts": 1.2
        })
        self.assertEqual(result, [])


if __name__ == "__main__":
    unittest.main()


    def test_match_markets_require_match_level_data(self):
        from src.statistics.audacious_bets import market_data_is_publishable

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
        from src.statistics.audacious_bets import market_data_is_publishable

        result = market_data_is_publishable(
            match_level_fields=["home_yellow_cards", "away_total_shots"],
            player_level_fields=[],
        )
        self.assertTrue(result["cards"])
        self.assertTrue(result["shots"])

    def test_null_player_shot_values_are_not_treated_as_zero(self):
        from src.statistics.audacious_bets import market_data_is_publishable

        result = market_data_is_publishable(
            match_level_fields=[],
            player_level_fields=["total_shots"],
            player_field_coverage={"total_shots": {"known": 10, "unknown": 3}},
        )
        self.assertEqual(
            result["player_shots_diagnostic"]["total_shots"],
            {"known": 10, "unknown": 3, "complete": False},
        )
