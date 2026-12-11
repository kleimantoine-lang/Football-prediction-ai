import sys
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.database.postgres import postgres_connection

path = ROOT / "data" / "player_data_audit" / "player_match_stats.jsonl"

with path.open(encoding="utf-8") as f:
    sample = json.loads(next(f))

print("=== INFORMATIONS DU FICHIER API ===")
for key, value in sample.items():
    if key not in ("raw_values", "field_status"):
        print(f"{key}: {value}")

print("\n=== STRUCTURE POSTGRESQL ===")
with postgres_connection() as conn:
    with conn.cursor() as cur:
        cur.execute("""
            SELECT column_name, data_type
            FROM information_schema.columns
            WHERE table_name = 'matches'
            ORDER BY ordinal_position
        """)
        for row in cur.fetchall():
            print(f"{row[0]}: {row[1]}")

        cur.execute("SELECT * FROM matches ORDER BY id LIMIT 2")
        columns = [desc[0] for desc in cur.description]
        print("\n=== DEUX MATCHS POSTGRESQL ===")
        for row in cur.fetchall():
            print(dict(zip(columns, row)))
