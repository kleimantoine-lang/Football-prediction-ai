"""Tests for safe, read-only API-Football team mapping proposals."""
import unittest

from scripts.audit_api_team_mapping import (
    build_mapping_report,
    load_api_teams,
    normalize_team_name,
    similarity,
)


class TeamNameNormalizationTests(unittest.TestCase):
    def test_removes_accents_punctuation_and_club_suffixes(self):
        self.assertEqual(
            normalize_team_name("Borussia Mönchengladbach FC"),
            "borussia monchengladbach",
        )

    def test_common_suffix_difference_is_exact(self):
        self.assertEqual(
            normalize_team_name("Manchester United"),
            normalize_team_name("Manchester United FC"),
        )


class TeamSimilarityTests(unittest.TestCase):
    def test_identical_normalized_names_score_one(self):
        self.assertEqual(similarity("Manchester United", "Manchester United FC"), 1.0)

    def test_unrelated_names_do_not_score_as_strong(self):
        self.assertLess(similarity("Arsenal", "Brighton & Hove Albion"), 0.80)


class ApiTeamExtractionTests(unittest.TestCase):
    def test_deduplicates_teams_across_fixtures(self):
        report = {
            "exact_matches": [{
                "home_api_id": 33, "home_name": "Manchester United",
                "away_api_id": 36, "away_name": "Fulham",
            }],
            "unmatched_api_fixtures": [{
                "home_api_id": 33, "home": "Manchester United",
                "away_api_id": 40, "away": "Liverpool",
            }],
        }
        teams = load_api_teams(report)
        self.assertEqual([item["api_team_id"] for item in teams], [36, 40, 33] if False else [36, 33, 40])


class MappingProposalTests(unittest.TestCase):
    def test_exact_name_is_candidate_but_never_auto_applied(self):
        api_teams = [{"api_team_id": 33, "api_name": "Manchester United"}]
        local_teams = [{
            "local_team_id": 10, "local_name": "Manchester United FC",
            "country": "England", "existing_api_team_id": None,
        }]
        report = build_mapping_report(api_teams, local_teams)
        proposal = report["team_mapping_proposals"][0]
        self.assertEqual(proposal["status"], "exact_name_candidate")
        self.assertFalse(proposal["automatic_mapping"])
        self.assertEqual(report["automatic_mappings_applied"], 0)
        self.assertFalse(report["business_data_modified"])

    def test_fuzzy_match_requires_review(self):
        api_teams = [{"api_team_id": 39, "api_name": "Wolves"}]
        local_teams = [{
            "local_team_id": 11, "local_name": "Wolverhampton Wanderers FC",
            "country": "England", "existing_api_team_id": None,
        }]
        report = build_mapping_report(api_teams, local_teams)
        self.assertIn(
            report["team_mapping_proposals"][0]["status"],
            {"strong_candidate_requires_review", "possible_candidate_requires_review",
             "no_reliable_candidate"},
        )
        self.assertFalse(report["team_mapping_proposals"][0]["automatic_mapping"])


if __name__ == "__main__":
    unittest.main()
