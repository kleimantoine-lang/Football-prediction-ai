"""Contract tests for the current Open-Matchday synchronization entry point."""
import unittest

from scripts.open_matchday_sync import main as open_matchday_main
from scripts.sync_fixtures import main as sync_fixtures_main


class SyncFixturesEntryPointTests(unittest.TestCase):
    def test_legacy_entry_point_delegates_to_open_matchday(self):
        self.assertIs(sync_fixtures_main, open_matchday_main)


if __name__ == "__main__":
    unittest.main()
