import json
import tempfile
import unittest
from pathlib import Path

from scripts.audit_player_source_db_parity import load_source


class PlayerSourceParityInputTests(unittest.TestCase):
    def test_loads_unique_fixture_player_keys(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "source.jsonl"
            rows = [
                {"fixture_id": 10, "player_id": 100, "player_name": "A"},
                {"fixture_id": 10, "player_id": 101, "player_name": "B"},
            ]
            path.write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")
            loaded = load_source(path)
            self.assertEqual(set(loaded), {(10, 100), (10, 101)})

    def test_rejects_duplicate_fixture_player_key(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "source.jsonl"
            row = {"fixture_id": 10, "player_id": 100, "player_name": "A"}
            path.write_text(
                json.dumps(row) + "\n" + json.dumps(row) + "\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "Doublon source"):
                load_source(path)


if __name__ == "__main__":
    unittest.main()
