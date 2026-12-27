"""Tests for descending, read-only API-Football fixture audits."""
import unittest
from datetime import date

from scripts.audit_api_fixture_mapping import is_season_access_error, match_fixtures
from scripts.audit_api_team_mapping import load_api_teams


class FixtureMatchingTests(unittest.TestCase):
    def test_unmatched_fixture_keeps_provider_team_ids(self):
        fixture = {
            "fixture_id": 9001, "competition": "Premier League",
            "match_date": date(2024, 8, 1), "home_name": "Manchester United",
            "away_name": "Fulham", "home_api_id": 33, "away_api_id": 36,
        }
        exact, ambiguous, unmatched = match_fixtures([fixture], [])
        self.assertEqual(exact, [])
        self.assertEqual(ambiguous, [])
        self.assertEqual(unmatched[0]["home_api_id"], 33)
        self.assertEqual(unmatched[0]["away_api_id"], 36)

    def test_exact_fixture_is_matched_by_normalized_name_and_date(self):
        fixture = {
            "fixture_id": 9002, "competition": "Premier League",
            "match_date": date(2024, 8, 1), "home_name": "Manchester United",
            "away_name": "Fulham", "home_api_id": 33, "away_api_id": 36,
        }
        local = [(7, "Premier League", date(2024, 8, 1), "Manchester United FC", "Fulham FC", "finished", 1, 0)]
        exact, ambiguous, unmatched = match_fixtures([fixture], local)
        self.assertEqual(len(exact), 1)
        self.assertEqual(exact[0]["local_match_id"], 7)
        self.assertEqual(unmatched, [])


class SeasonAccessTests(unittest.TestCase):
    def test_free_plan_season_restriction_is_skippable(self):
        error = RuntimeError("Free plans do not have access to this season, try from 2022 to 2024")
        self.assertTrue(is_season_access_error(error))

    def test_network_or_quota_error_is_not_treated_as_plan_restriction(self):
        self.assertFalse(is_season_access_error(RuntimeError("HTTP 429 quota exceeded")))


class TeamExtractionTests(unittest.TestCase):
    def test_team_ids_are_extracted_from_ambiguous_fixtures(self):
        report = {
            "exact_matches": [],
            "ambiguous_matches": [{
                "home_api_id": 33, "home_name": "Manchester United",
                "away_api_id": 36, "away_name": "Fulham",
            }],
            "unmatched_api_fixtures": [],
        }
        teams = load_api_teams(report)
        self.assertEqual({team["api_team_id"] for team in teams}, {33, 36})


if __name__ == "__main__":
    unittest.main()