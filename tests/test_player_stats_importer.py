import json
from pathlib import Path
import tempfile
import unittest

from scripts.import_player_match_stats import (
    load_source,
    make_record,
    normalize,
    parse_stat,
)


class PlayerStatsImporterTests(unittest.TestCase):
    def test_club_aliases_match_database_names(self):
        self.assertEqual(normalize("Wolves"), normalize("Wolverhampton Wanderers FC"))
        self.assertEqual(normalize("Metz"), normalize("FC Metz"))
        self.assertEqual(normalize("Brighton"), normalize("Brighton & Hove Albion FC"))
        self.assertEqual(normalize("Verona"), normalize("Hellas Verona FC"))

    def test_preserves_null_zero_and_positive_values(self):
        self.assertIsNone(parse_stat(None, "null", "goals"))
        self.assertEqual(parse_stat(0, "zero", "assists"), 0)
        self.assertEqual(parse_stat(3, "value", "total_shots"), 3)
        self.assertIsNone(parse_stat("MISSING", "missing", "tackles"))

    def test_rejects_zero_marked_as_value(self):
        with self.assertRaises(ValueError):
            parse_stat(0, "value", "goals")

    def test_rejects_nonzero_marked_as_zero(self):
        with self.assertRaises(ValueError):
            parse_stat(1, "zero", "assists")

    def test_rejects_unknown_status(self):
        with self.assertRaises(ValueError):
            parse_stat(1, "unknown", "goals")

    def test_rejects_negative_statistics(self):
        with self.assertRaises(ValueError):
            parse_stat(-1, "value", "goals")

    def test_loads_valid_jsonl_and_checks_minutes_consistency(self):
        row = {
            "fixture_id": 123,
            "player_id": 456,
            "player_name": "Example Player",
            "date": "2024-01-01",
            "league": "Premier League",
            "home": "Arsenal",
            "away": "Chelsea",
            "team": "Arsenal",
            "position": "Attacker",
            "minutes": 90,
            "raw_values": {
                "minutes": 90, "goals": None, "assists": 0,
                "total_shots": None, "shots_on_target": None,
                "key_passes": None, "total_passes": None, "tackles": None,
            },
            "field_status": {
                "minutes": "value", "goals": "null", "assists": "zero",
                "total_shots": "null", "shots_on_target": "null",
                "key_passes": "null", "total_passes": "null", "tackles": "null",
            },
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "rows.jsonl"
            path.write_text(json.dumps(row) + "\n", encoding="utf-8")
            rows, fixtures = load_source(path)
        self.assertEqual(len(rows), 1)
        self.assertEqual(len(fixtures), 1)

    def test_rejects_minutes_disagreement(self):
        row = {
            "fixture_id": 123,
            "player_id": 456,
            "player_name": "Example Player",
            "date": "2024-01-01",
            "league": "Premier League",
            "home": "Arsenal",
            "away": "Chelsea",
            "team": "Arsenal",
            "minutes": 89,
            "raw_values": {
                "minutes": 90, "goals": None, "assists": 0,
                "total_shots": None, "shots_on_target": None,
                "key_passes": None, "total_passes": None, "tackles": None,
            },
            "field_status": {
                "minutes": "value", "goals": "null", "assists": "zero",
                "total_shots": "null", "shots_on_target": "null",
                "key_passes": "null", "total_passes": "null", "tackles": "null",
            },
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "rows.jsonl"
            path.write_text(json.dumps(row) + "\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Minutes contradictoires"):
                load_source(path)

    def test_maps_player_team_to_correct_match_team_id(self):
        match = {
            "match_id": 42,
            "home_team_id": 7,
            "home_name": "Arsenal FC",
            "away_team_id": 8,
            "away_name": "Chelsea FC",
        }
        row = {
            "fixture_id": 123,
            "player_id": 456,
            "player_name": "Example Player",
            "team": "Arsenal",
            "position": "Attacker",
            "raw_values": {
                "minutes": 90, "goals": None, "assists": 0,
                "total_shots": None, "shots_on_target": None,
                "key_passes": None, "total_passes": None, "tackles": None,
            },
            "field_status": {
                "minutes": "value", "goals": "null", "assists": "zero",
                "total_shots": "null", "shots_on_target": "null",
                "key_passes": "null", "total_passes": "null", "tackles": "null",
            },
        }
        record = make_record(row, match)
        self.assertEqual(record["match_id"], 42)
        self.assertEqual(record["team_id"], 7)
        self.assertIsNone(record["goals"])
        self.assertEqual(record["assists"], 0)


from scripts.audit_player_identity import analyze_rows, normalize_player_name


class PlayerIdentityAuditTests(unittest.TestCase):
    @staticmethod
    def observation(
        player_id=100,
        name="Example Player",
        team_id=1,
        team="Arsenal",
        fixture_id=9001,
        match_date="2024-01-01",
        raw_player_id=None,
        raw_player_name=None,
        raw_fixture_id=None,
    ):
        return {
            "provider": "api_football",
            "provider_player_id": player_id,
            "player_name": name,
            "team_id": team_id,
            "team_name": team,
            "match_id": fixture_id + 100,
            "provider_fixture_id": fixture_id,
            "match_date": match_date,
            "competition": "Premier League",
            "position": "Midfielder",
            "minutes": 90,
            "raw_player_id": str(raw_player_id) if raw_player_id is not None else None,
            "raw_player_name": raw_player_name,
            "raw_fixture_id": str(raw_fixture_id) if raw_fixture_id is not None else None,
        }

    def test_normalizes_accents_and_punctuation_without_alias_guessing(self):
        self.assertEqual(
            normalize_player_name("Nico O’Reilly"),
            normalize_player_name("Nico O'Reilly"),
        )
        self.assertNotEqual(
            normalize_player_name("Carlos Borges"),
            normalize_player_name("Carlos Forbs"),
        )

    def test_flags_same_provider_id_across_teams_and_names_as_high_priority(self):
        rows = [
            self.observation(
                player_id=293297, name="John Finn", team_id=10, team="Getafe",
                fixture_id=1208603, match_date="2024-11-10",
                raw_player_id=293297, raw_player_name="John Finn", raw_fixture_id=1208603,
            ),
            self.observation(
                player_id=293297, name="John Patrick", team_id=20, team="Reims",
                fixture_id=1213942, match_date="2025-02-16",
                raw_player_id=293297, raw_player_name="John Patrick", raw_fixture_id=1213942,
            ),
        ]
        report = analyze_rows(rows)
        candidate = report["flagged_players"][0]
        self.assertEqual(candidate["classification"], "multiple_teams_and_names")
        self.assertEqual(candidate["priority"], "high")
        self.assertEqual(candidate["team_count"], 2)
        self.assertEqual(candidate["name_count"], 2)
        self.assertEqual(len(report["flagged_observations"]), 2)

    def test_same_team_name_change_is_review_not_automatic_collision(self):
        rows = [
            self.observation(player_id=282126, name="Carlos Borges", team_id=7, team="Wolves"),
            self.observation(
                player_id=282126, name="Carlos Forbs", team_id=7, team="Wolves",
                fixture_id=9002, match_date="2025-02-16",
            ),
        ]
        candidate = analyze_rows(rows)["flagged_players"][0]
        self.assertEqual(candidate["classification"], "name_variants_review")
        self.assertEqual(candidate["priority"], "medium")
        self.assertEqual(candidate["team_count"], 1)

    def test_accent_and_apostrophe_variants_are_low_priority(self):
        rows = [
            self.observation(name="Nico O'Reilly"),
            self.observation(name="Nico O’Reilly", fixture_id=9002, match_date="2025-02-01"),
        ]
        candidate = analyze_rows(rows)["flagged_players"][0]
        self.assertEqual(candidate["classification"], "formatting_variants")
        self.assertEqual(candidate["priority"], "low")
        self.assertEqual(candidate["normalized_name_count"], 1)

    def test_raw_provider_id_mismatch_is_critical(self):
        row = self.observation(
            player_id=100, raw_player_id=999, raw_player_name="Example Player",
            raw_fixture_id=9001,
        )
        candidate = analyze_rows([row])["flagged_players"][0]
        self.assertEqual(candidate["classification"], "raw_identity_mismatch")
        self.assertEqual(candidate["priority"], "critical")
        self.assertEqual(candidate["raw_player_id_mismatch_count"], 1)

    def test_consistent_identity_is_not_flagged(self):
        row = self.observation(
            raw_player_id=100, raw_player_name="Example Player", raw_fixture_id=9001,
        )
        report = analyze_rows([row])
        self.assertEqual(report["flagged_provider_players"], 0)
        self.assertEqual(report["flagged_observations"], [])


if __name__ == "__main__":
    unittest.main()
