"""Guard user-facing guidance for the current local fixture synchronizer."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
UPCOMING_MATCHES = ROOT / "src" / "ui" / "upcoming_matches.py"
README = ROOT / "README.md"


class LocalFixtureSyncGuidanceTests(unittest.TestCase):
    def test_empty_calendar_has_a_clear_empty_state(self):
        source = UPCOMING_MATCHES.read_text(encoding="utf-8")
        self.assertIn("Aucun match à venir pour ce championnat.", source)

    def test_readme_documents_current_open_matchday_sync(self):
        readme = README.read_text(encoding="utf-8")
        self.assertIn("Open-Matchday", readme)
        self.assertIn(r".\.venv\Scripts\python.exe .\scripts\sync_fixtures.py", readme)
        self.assertIn("PostgreSQL local", readme)


if __name__ == "__main__":
    unittest.main()
