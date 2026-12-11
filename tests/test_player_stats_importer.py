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


if __name__ == "__main__":
    unittest.main()
