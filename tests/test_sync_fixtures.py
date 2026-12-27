import unittest
from datetime import date

from scripts.sync_fixtures import (
    extract_final_score,
    map_provider_status,
    season_labels,
    sync_fixture,
)


class FakeCursor:
    def __init__(self, existing=None, candidates=None):
        self.existing = existing
        self.candidates = candidates or []
        self.last_query = ""
        self.params = None
        self.executed = []

    def execute(self, query, params=None):
        self.last_query = " ".join(query.split()).lower()
        self.params = params
        self.executed.append((self.last_query, params))

    def fetchone(self):
        if "where api_fixture_id" in self.last_query:
            return self.existing
        return None

    def fetchall(self):
        if "where competition" in self.last_query:
            return self.candidates
        return []


def fixture(status="FT", goals=(2, 1)):
    return {
        "fixture_id": 9001,
        "competition": "Ligue 1",
        "match_date": date(2026, 12, 20),
        "home_api_id": 100,
        "away_api_id": 200,
        "status_code": status,
        "score": goals if status in {"FT", "AET", "PEN"} else None,
    }


class SeasonTests(unittest.TestCase):
    def test_current_and_previous_seasons(self):
        self.assertEqual(season_labels(date(2026, 12, 27)), [2026, 2025])
        self.assertEqual(season_labels(date(2027, 3, 1)), [2026, 2025])
        self.assertEqual(season_labels(date(2027, 7, 1)), [2027, 2026])


class StatusTests(unittest.TestCase):
    def test_status_mapping(self):
        self.assertEqual(map_provider_status("FT"), "finished")
        self.assertEqual(map_provider_status("PST"), "postponed")
        self.assertEqual(map_provider_status("CANC"), "cancelled")
        self.assertEqual(map_provider_status("NS"), "scheduled")
        self.assertEqual(map_provider_status("1H"), "live")
        self.assertIsNone(map_provider_status("UNKNOWN"))

    def test_only_final_statuses_expose_final_score(self):
        self.assertEqual(extract_final_score({
            "fixture": {"status": {"short": "AET"}},
            "goals": {"home": 2, "away": 1},
        }), (2, 1))
        self.assertIsNone(extract_final_score({
            "fixture": {"status": {"short": "1H"}},
            "goals": {"home": 1, "away": 0},
        }))
        self.assertIsNone(extract_final_score({
            "fixture": {"status": {"short": "FT"}},
            "goals": {"home": 1, "away": None},
        }))


class FixtureSyncTests(unittest.TestCase):
    def test_skips_unmapped_teams(self):
        cursor = FakeCursor()
        self.assertEqual(sync_fixture(cursor, fixture(), {100: 10}), "unmapped")
        self.assertEqual(cursor.executed, [])

    def test_updates_final_score_for_known_fixture(self):
        cursor = FakeCursor(existing=(7, 1, 0, "scheduled"))
        result = sync_fixture(cursor, fixture(), {100: 10, 200: 20})
        self.assertEqual(result, "updated")
        update = [sql for sql, _ in cursor.executed if sql.startswith("update")]
        self.assertEqual(len(update), 1)
        self.assertIn("home_goals = %s", update[0])

    def test_never_erases_existing_final_score_when_provider_score_missing(self):
        cursor = FakeCursor(existing=(7, 2, 1, "finished"))
        result = sync_fixture(cursor, fixture(status="NS", goals=None), {100: 10, 200: 20})
        self.assertEqual(result, "unchanged")
        update = [sql for sql, _ in cursor.executed if sql.startswith("update")]
        self.assertEqual(len(update), 1)
        self.assertIn("api_fixture_id", update[0])
        self.assertNotIn("home_goals =", update[0])

    def test_does_not_mark_finished_without_complete_score(self):
        cursor = FakeCursor(existing=None, candidates=[])
        self.assertEqual(
            sync_fixture(cursor, fixture(status="FT", goals=None), {100: 10, 200: 20}),
            "skipped",
        )
        self.assertFalse(any(sql.startswith("insert") for sql, _ in cursor.executed))

    def test_inserts_new_fixture_when_both_teams_are_mapped(self):
        cursor = FakeCursor(existing=None, candidates=[])
        result = sync_fixture(cursor, fixture(), {100: 10, 200: 20})
        self.assertEqual(result, "inserted")
        inserts = [sql for sql, _ in cursor.executed if sql.startswith("insert into public.matches")]
        self.assertEqual(len(inserts), 1)

    def test_skips_ambiguous_date_fallback(self):
        cursor = FakeCursor(existing=None, candidates=[
            (7, None, None, "scheduled"),
            (8, None, None, "scheduled"),
        ])
        self.assertEqual(sync_fixture(cursor, fixture(), {100: 10, 200: 20}), "ambiguous")
        self.assertFalse(any(sql.startswith("insert") for sql, _ in cursor.executed))


if __name__ == "__main__":
    unittest.main()
