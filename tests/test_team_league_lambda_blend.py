import unittest

from src.statistics.calibrated_prediction import (
    TEAM_LEAGUE_WEIGHT,
    blend_team_and_league_lambdas,
)


class TeamLeagueBlendTests(unittest.TestCase):
    def test_production_weight_is_thirty_percent_team_signal(self):
        self.assertEqual(TEAM_LEAGUE_WEIGHT, 0.30)

    def test_blends_expected_goals_toward_league_average(self):
        home, away = blend_team_and_league_lambdas(
            2.0, 0.8, {"home": 1.5, "away": 1.1}
        )
        self.assertAlmostEqual(home, 1.65)
        self.assertAlmostEqual(away, 1.01)

    def test_zero_team_weight_returns_league_baseline(self):
        self.assertEqual(
            blend_team_and_league_lambdas(
                2.0, 0.8, {"home": 1.5, "away": 1.1}, team_weight=0.0
            ),
            (1.5, 1.1),
        )

    def test_full_team_weight_returns_team_lambdas(self):
        self.assertEqual(
            blend_team_and_league_lambdas(
                2.0, 0.8, {"home": 1.5, "away": 1.1}, team_weight=1.0
            ),
            (2.0, 0.8),
        )

    def test_invalid_weight_is_rejected(self):
        with self.assertRaises(ValueError):
            blend_team_and_league_lambdas(
                2.0, 0.8, {"home": 1.5, "away": 1.1}, team_weight=1.1
            )


if __name__ == "__main__":
    unittest.main()
