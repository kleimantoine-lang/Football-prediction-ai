import unittest
from datetime import date

from scripts.import_openfootball_results import (
    normalize_team_name,
    resolve_team_id,
    parse_final_score,
    season_labels,
)


class TeamNormalizationTests(unittest.TestCase):
    def test_removes_common_club_suffixes(self):
        self.assertEqual(normalize_team_name("Arsenal FC"), "arsenal")
        self.assertEqual(normalize_team_name("AFC Bournemouth"), "bournemouth")
        self.assertEqual(normalize_team_name("Paris Saint-Germain FC"), "paris saint germain")

    def test_normalizes_accents_and_punctuation(self):
        self.assertEqual(normalize_team_name("Atlético de Madrid"), "atletico de madrid")
        self.assertEqual(normalize_team_name("Brighton & Hove Albion FC"), "brighton and hove albion")

    def test_resolves_only_explicit_aliases_to_existing_unique_targets(self):
        lookup = {
            "olympique de marseille": 10,
            "stade rennais fc 1901": 11,
            "rc strasbourg alsace": 12,
            "es troyes": 13,
        }
        self.assertEqual(resolve_team_id("Olympique Marseille", lookup), 10)
        self.assertEqual(resolve_team_id("Stade Rennais", lookup), 11)
        self.assertEqual(resolve_team_id("RC Strasbourg", lookup), 12)
        self.assertEqual(resolve_team_id("ESTAC Troyes", lookup), 13)

    def test_alias_does_not_guess_when_target_is_missing_or_ambiguous(self):
        self.assertIsNone(resolve_team_id("FC Bayern München", {}))
        self.assertIsNone(resolve_team_id("RC Lens", {"racing club de lens": 20}))


class ScoreParsingTests(unittest.TestCase):
    def test_reads_only_complete_full_time_score(self):
        self.assertEqual(parse_final_score({"score": {"ht": [1, 0], "ft": [2, 1]}}), (2, 1))
        self.assertIsNone(parse_final_score({"score": {"ht": [1, 0]}}))
        self.assertIsNone(parse_final_score({"score": [0, 0]}))
        self.assertIsNone(parse_final_score({"score": {"ft": [1, None]}}))
        self.assertIsNone(parse_final_score({"score": {"ft": [-1, 0]}}))


class SeasonTests(unittest.TestCase):
    def test_builds_inclusive_season_range(self):
        self.assertEqual(
            season_labels(2024, 2026),
            ["2024-25", "2025-26", "2026-27"],
        )

    def test_rejects_invalid_or_excessive_range(self):
        with self.assertRaises(ValueError):
            season_labels(2027, 2026)
        with self.assertRaises(ValueError):
            season_labels(1900, 1950)


if __name__ == "__main__":
    unittest.main()
