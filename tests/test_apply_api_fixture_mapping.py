import unittest

from scripts.apply_api_fixture_mapping import build_fixture_plan


class FixtureMappingPlanTests(unittest.TestCase):
    def fixture(self, fixture_id=1001, match_id=501):
        return {
            "fixture_id": fixture_id,
            "local_match_id": match_id,
            "home_api_id": 10,
            "away_api_id": 20,
        }

    def test_builds_plan_from_exact_matches_only(self):
        plan = build_fixture_plan({
            "exact_matches": [self.fixture()],
            "ambiguous_matches": [self.fixture(1002, 502)],
            "unmatched_api_fixtures": [self.fixture(1003, 503)],
        })
        self.assertEqual(plan, [{
            "fixture_id": 1001,
            "match_id": 501,
            "home_api_id": 10,
            "away_api_id": 20,
        }])

    def test_rejects_duplicate_fixture_ids(self):
        with self.assertRaisesRegex(ValueError, "dupliqué"):
            build_fixture_plan({"exact_matches": [
                self.fixture(1001, 501), self.fixture(1001, 502)
            ]})

    def test_rejects_duplicate_local_match_ids(self):
        with self.assertRaisesRegex(ValueError, "plusieurs fixtures"):
            build_fixture_plan({"exact_matches": [
                self.fixture(1001, 501), self.fixture(1002, 501)
            ]})

    def test_rejects_missing_team_ids(self):
        item = self.fixture()
        item["home_api_id"] = None
        with self.assertRaisesRegex(ValueError, "IDs équipes API manquants"):
            build_fixture_plan({"exact_matches": [item]})

    def test_rejects_empty_exact_matches(self):
        with self.assertRaisesRegex(ValueError, "aucune correspondance"):
            build_fixture_plan({"exact_matches": []})


if __name__ == "__main__":
    unittest.main()
