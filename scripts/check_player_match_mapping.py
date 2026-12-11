
import sys
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.database.postgres import postgres_connection

path = ROOT / "data" / "player_data_audit" / "player_match_stats.jsonl"

fixture_ids = set()

with path.open(encoding="utf-8") as f:
    for line in f:
        try:
            row = json.loads(line)
            fixture_ids.add(int(row["fixture_id"]))
        except (ValueError, KeyError, json.JSONDecodeError):
            continue

with postgres_connection() as conn:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id FROM matches WHERE id = ANY(%s)",
            (list(fixture_ids),)
        )
        found = {int(row[0]) for row in cur.fetchall()}

print("Matchs API dans le fichier :", len(fixture_ids))
print("Correspondances directes :", len(found))
print("Sans correspondance :", len(fixture_ids - found))

print("\nExemples sans correspondance :")
for fixture_id in sorted(fixture_ids - found)[:10]:
    print(fixture_id)
