import unittest
from datetime import date

from scripts.open_matchday_sync import choose_candidate, parse_score, parse_match_date


class OpenMatchdaySyncTests(unittest.TestCase):
    def test_exact_or_near_date_match_is_reused(self):
        candidate = (12, date(2026, 8, 21), None, None, "scheduled")
        decision, selected = choose_candidate([candidate], date(2026, 8, 22))
        self.assertEqual(decision, "matched")
        self.assertEqual(selected, candidate)

    def test_multiple_near_matches_are_ambiguous(self):
        candidates = [
            (12, date(2026, 8, 21), None, None, "scheduled"),
            (13, date(2026, 8, 23), None, None, "scheduled"),
        ]
        decision, selected = choose_candidate(candidates, date(2026, 8, 22))
        self.assertEqual(decision, "ambiguous")
        self.assertIsNone(selected)

    def test_large_date_gap_is_not_guessed(self):
        candidate = (12, date(2026, 8, 21), None, None, "scheduled")
        decision, selected = choose_candidate([candidate], date(2026, 9, 15))
        self.assertEqual(decision, "date_mismatch")
        self.assertIsNone(selected)

    def test_missing_pair_is_insert_candidate(self):
        self.assertEqual(choose_candidate([], date(2026, 8, 22)), ("new", None))

    def test_score_validation(self):
        self.assertEqual(parse_score("2", "1"), (2, 1))
        with self.assertRaises(ValueError):
            parse_score("", "1")
        with self.assertRaises(ValueError):
            parse_score("-1", "0")

    def test_date_must_belong_to_current_season(self):
        self.assertEqual(parse_match_date("2026-08-01"), date(2026, 8, 1))
        with self.assertRaises(ValueError):
            parse_match_date("2025-08-01")


if __name__ == "__main__":
    unittest.main()
