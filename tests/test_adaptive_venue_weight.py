import unittest
from unittest.mock import patch

from src.statistics import prediction_engine as engine


class AdaptiveVenueWeightTests(unittest.TestCase):
    def setUp(self):
        self.league = {"home": 1.5, "away": 1.2, "overall": 1.35}

    def _run_strengths(self, venue_count):
        general_rows = [
            (None, 2, 1, 10, 20),
            (None, 1, 1, 20, 10),
            (None, 3, 0, 10, 30),
            (None, 0, 2, 40, 10),
            (None, 1, 0, 10, 50),
        ]
        venue_rows = general_rows[:venue_count]
        general_stats = {"matches": 5, "scored": 1.4, "conceded": 1.0}
        venue_stats = (
            {"matches": venue_count, "scored": 2.0, "conceded": 0.5}
            if venue_count else None
        )
        with (
            patch.object(engine, "get_recent_matches",
                         side_effect=[general_rows, venue_rows]),
            patch.object(engine, "calculate_weighted_statistics",
                         side_effect=[general_stats, venue_stats]),
        ):
            return engine.calculate_team_strengths(
                cursor=None,
                team_id=10,
                competition="Test League",
                league_averages=self.league,
                venue="home",
            )

    def test_two_venue_matches_reduce_venue_weight_to_40_percent(self):
        result = self._run_strengths(2)
        self.assertIsNotNone(result)
        self.assertEqual(result["venue_matches"], 2)
        self.assertAlmostEqual(result["venue_weight"], 0.40)
        self.assertAlmostEqual(result["general_weight"], 0.60)
        venue_attack = 2.0 / self.league["home"]
        general_attack = 1.4 / self.league["overall"]
        self.assertAlmostEqual(
            result["attack_strength"],
            0.40 * venue_attack + 0.60 * general_attack,
        )

    def test_three_or_more_venue_matches_keep_standard_weight(self):
        result = self._run_strengths(3)
        self.assertAlmostEqual(result["venue_weight"], 0.60)
        self.assertAlmostEqual(result["general_weight"], 0.40)

    def test_one_venue_match_uses_only_20_percent_venue_weight(self):
        result = self._run_strengths(1)
        self.assertAlmostEqual(result["venue_weight"], 0.20)
        self.assertAlmostEqual(result["general_weight"], 0.80)

    def test_zero_venue_matches_falls_back_to_general_history(self):
        result = self._run_strengths(0)
        self.assertIsNotNone(result)
        self.assertEqual(result["venue_matches"], 0)
        self.assertEqual(result["venue_weight"], 0)
        self.assertEqual(result["general_weight"], 1)
        self.assertIsNone(result["venue_stats"])
        self.assertAlmostEqual(
            result["attack_strength"],
            1.4 / self.league["overall"],
        )

    def test_general_history_minimum_is_still_required(self):
        with patch.object(engine, "get_recent_matches",
                          side_effect=[[(None, 1, 0, 10, 20)] * 4, []]):
            result = engine.calculate_team_strengths(
                cursor=None,
                team_id=10,
                competition="Test League",
                league_averages=self.league,
                venue="home",
            )
        self.assertIsNone(result)

    def test_negative_venue_count_is_rejected(self):
        with self.assertRaises(ValueError):
            engine.blend_strength(1.0, 1.0, -1)


if __name__ == "__main__":
    unittest.main()
