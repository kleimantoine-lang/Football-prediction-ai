"""Unit tests for deterministic OpenFootball fixture parsing and upserts."""
from datetime import date
import unittest

from scripts.sync_fixtures import extract_full_time_score, season_labels, upsert_match


class FakeCursor:
    def __init__(self, existing_match=None):
        self.existing_match = existing_match
        self.last_query = ""
        self.params = None
        self.executed = []
        self.team_ids = {"Home FC": 10, "Away FC": 20}

    def execute(self, query, params=None):
        self.last_query = " ".join(query.split()).lower()
        self.params = params
        self.executed.append((self.last_query, params))

    def fetchone(self):
        if "from public.teams" in self.last_query:
            team_name = self.params[0]
            team_id = self.team_ids.get(team_name)
            return (team_id,) if team_id is not None else None
        if "from public.matches" in self.last_query:
            return self.existing_match
        if "returning id" in self.last_query:
            return (99,)
        return None


class SeasonLabelTests(unittest.TestCase):
    def test_july_starts_new_season(self):
        self.assertEqual(
            season_labels(date(2026, 7, 1)),
            ["2024-25", "2026-27"] if False else ["2025-26", "2026-27"],
        )

    def test_june_stays_in_previous_season(self):
        self.assertEqual(
            season_labels(date(2026, 6, 30)),
            ["2024-25", "2025-26"],
        )


class FullTimeScoreTests(unittest.TestCase):
    def test_extracts_openfootball_dict_score(self):
        self.assertEqual(
            extract_full_time_score({"score": {"ft": [2, 1]}}),
            (2, 1),
        )

    def test_extracts_legacy_list_score(self):
        self.assertEqual(extract_full_time_score({"score": [0, 0]}), (0, 0))

    def test_rejects_missing_or_invalid_score(self):
        self.assertIsNone(extract_full_time_score({}))
        self.assertIsNone(extract_full_time_score({"score": {"ft": [1, None]}}))
        self.assertIsNone(extract_full_time_score({"score": {"ft": ["1", "0"]}}))


class MatchUpsertTests(unittest.TestCase):
    def _match(self, score=None):
        value = {
            "date": "2026-12-20",
            "team1": "Home FC",
            "team2": "Away FC",
        }
        if score is not None:
            value["score"] = {"ft": score}
        return value

    def test_missing_provider_score_never_erases_existing_final_score(self):
        cursor = FakeCursor(existing_match=(7, 2, 1, "finished"))
        result = upsert_match(cursor, "Ligue 1", "France", self._match())
        updates = [sql for sql, _ in cursor.executed if sql.startswith("update")]
        self.assertEqual(result, "unchanged")
        self.assertEqual(updates, [])

    def test_new_final_score_updates_existing_match(self):
        cursor = FakeCursor(existing_match=(7, 1, 0, "scheduled"))
        result = upsert_match(cursor, "Ligue 1", "France", self._match([2, 0]))
        updates = [sql for sql, _ in cursor.executed if sql.startswith("update")]
        self.assertEqual(result, "updated")
        self.assertEqual(len(updates), 1)
        self.assertIn("home_goals = %s", updates[0])

    def test_identical_final_score_is_unchanged(self):
        cursor = FakeCursor(existing_match=(7, 2, 0, "finished"))
        result = upsert_match(cursor, "Ligue 1", "France", self._match([2, 0]))
        self.assertEqual(result, "unchanged")

    def test_new_fixture_is_inserted(self):
        cursor = FakeCursor(existing_match=None)
        result = upsert_match(cursor, "Ligue 1", "France", self._match())
        inserts = [sql for sql, _ in cursor.executed if sql.startswith("insert into public.matches")]
        self.assertEqual(result, "inserted")
        self.assertEqual(len(inserts), 1)


if __name__ == "__main__":
    unittest.main()
