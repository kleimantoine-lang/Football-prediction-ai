from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "migrations" / "20261211_01_player_module.sql"


class PlayerModuleMigrationContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sql = MIGRATION.read_text(encoding="utf-8").lower()
        cls.normalized_sql = " ".join(cls.sql.split())

    def test_migration_file_exists_and_is_transactional(self):
        self.assertTrue(MIGRATION.is_file())
        self.assertIn("begin;", self.normalized_sql)
        self.assertIn("commit;", self.normalized_sql)

    def test_creates_only_the_five_isolated_player_tables(self):
        expected = {
            "player_match_stats",
            "player_predictions",
            "player_prediction_odds",
            "player_prediction_results",
            "player_model_runs",
        }
        created = set(re.findall(
            r"create table if not exists public\.(\w+)", self.normalized_sql
        ))
        self.assertEqual(created, expected)

    def test_does_not_mutate_existing_core_tables(self):
        self.assertNotRegex(
            self.normalized_sql,
            r"\b(alter|drop|truncate)\s+table\s+"
            r"(public\.)?(matches|teams|prediction_history)\b",
        )
        self.assertNotIn("delete from public.matches", self.normalized_sql)
        self.assertNotIn("delete from public.teams", self.normalized_sql)

    def test_null_zero_and_missing_provenance_are_preserved(self):
        self.assertIn("raw_values jsonb", self.normalized_sql)
        self.assertIn("field_status jsonb", self.normalized_sql)
        self.assertIn("null values remain unknown", self.normalized_sql)
        self.assertNotRegex(
            self.normalized_sql, r"coalesce\([^)]*(goals|assists)"
        )

    def test_import_identity_is_idempotent(self):
        self.assertIn(
            "unique (provider, provider_fixture_id, provider_player_id)",
            self.normalized_sql,
        )

    def test_probability_and_odds_constraints_exist(self):
        self.assertIn("probability > 0 and probability <= 1", self.normalized_sql)
        self.assertIn("fair_odds > 1", self.normalized_sql)
        self.assertIn("odds > 1", self.normalized_sql)

    def test_prediction_odds_are_limited_to_supported_bookmakers(self):
        self.assertIn(
            "bookmaker in ('winamax', 'betclic')", self.normalized_sql
        )

    def test_prediction_markets_match_initial_blueprint(self):
        self.assertIn(
            "market in ('goals', 'assists', 'total_shots', 'shots_on_target')",
            self.normalized_sql,
        )

    def test_match_and_team_foreign_key_types_are_discovered(self):
        self.assertIn(
            "format_type(a.atttypid, a.atttypmod)", self.normalized_sql
        )
        self.assertIn("references public.matches(id)", self.normalized_sql)
        self.assertIn("references public.teams(id)", self.normalized_sql)


if __name__ == "__main__":
    unittest.main()
