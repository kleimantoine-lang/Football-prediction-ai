"""Guard the user-facing instructions for the local fixture synchronizer."""
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
UPCOMING_MATCHES = ROOT / "src" / "ui" / "upcoming_matches.py"
README = ROOT / "README.md"


class LocalFixtureSyncGuidanceTests(unittest.TestCase):
    def test_empty_calendar_points_to_the_local_sync_command(self):
        source = UPCOMING_MATCHES.read_text(encoding="utf-8")
        self.assertIn("python scripts/sync_fixtures.py", source)
        self.assertNotIn("workflow de synchronisation GitHub Actions", source)

    def test_readme_documents_local_postgres_sync(self):
        readme = README.read_text(encoding="utf-8")
        self.assertIn("python scripts/sync_fixtures.py", readme)
        self.assertIn("PostgreSQL local", readme)


if __name__ == "__main__":
    unittest.main()
