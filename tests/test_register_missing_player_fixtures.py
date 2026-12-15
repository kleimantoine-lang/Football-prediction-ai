import json
import tempfile
import unittest
from pathlib import Path

from scripts.register_missing_player_fixtures import (
    FIXTURES, load_and_validate_source, normalize_team, team_key,
)


class TeamNormalizationTests(unittest.TestCase):
    def test_known_club_aliases_match(self):
        self.assertEqual(team_key("FC Metz"), team_key("Metz"))
        self.assertEqual(team_key("Stade de Reims"), team_key("Reims"))
        self.assertEqual(team_key("SV 07 Elversberg"), team_key("SV Elversberg"))
        self.assertEqual(team_key("1. FC Heidenheim 1846"), team_key("1. FC Heidenheim"))

    def test_normalization_removes_accents_and_punctuation(self):
        self.assertEqual(normalize_team("Équipe-Test FC"), "equipe test fc")


class SourceFixtureValidationTests(unittest.TestCase):
    def _row(self, fixture_id, player_id):
        fixture = FIXTURES[fixture_id]
        return {
            "fixture_id": fixture_id,
            "date": fixture["date"] + "T18:00:00+00:00",
            "league": fixture["competition"],
            "home": fixture["home"],
            "away": fixture["away"],
            "team": fixture["home"],
            "player_id": player_id,
            "player_name": f"Player {player_id}",
        }

    def _write(self, rows):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "source.jsonl"
        path.write_text(
            "\\n".join(json.dumps(row) for row in rows) + "\\n",
            encoding="utf-8",
        )
        return path

    def _all_rows(self):
        return [
            self._row(fixture_id, player_id)
            for fixture_id in FIXTURES
            for player_id in range(40)
        ]

    def test_accepts_exactly_40_observations_per_fixture(self):
        grouped = load_and_validate_source(self._write(self._all_rows()))
        self.assertEqual(
            {key: len(value) for key, value in grouped.items()},
            {1375858: 40, 1375863: 40},
        )

    def test_rejects_missing_observation(self):
        rows = [
            self._row(fixture_id, player_id)
            for fixture_id in FIXTURES
            for player_id in range(39 if fixture_id == 1375863 else 40)
        ]
        with self.assertRaisesRegex(ValueError, "Nombre d'observations inattendu"):
            load_and_validate_source(self._write(rows))

    def test_rejects_duplicate_fixture_player(self):
        rows = self._all_rows()
        rows.append(self._row(1375858, 0))
        with self.assertRaisesRegex(ValueError, "Doublon fixture/joueur"):
            load_and_validate_source(self._write(rows))

    def test_rejects_mismatched_match_metadata(self):
        rows = self._all_rows()
        rows[0]["home"] = "Un autre club"
        with self.assertRaisesRegex(ValueError, "Équipe domicile incohérente"):
            load_and_validate_source(self._write(rows))


if __name__ == "__main__":
    unittest.main()
