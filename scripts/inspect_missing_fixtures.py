import sys
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.database.postgres import postgres_connection

DATA = ROOT / "data" / "player_data_audit" / "player_match_stats.jsonl"
TARGETS = {1375863, 1375858}
fixtures = {}

with DATA.open(encoding="utf-8") as f:
    for line in f:
        row = json.loads(line)
        if int(row["fixture_id"]) in TARGETS:
            fixtures[int(row["fixture_id"])] = row

print("\n========== INFORMATIONS API CONSERVÉES ==========")
for fixture_id, row in fixtures.items():
    print(json.dumps(row, ensure_ascii=False, indent=2))

print("\n========== RECHERCHE DANS TOUT POSTGRESQL ==========")

with postgres_connection() as conn:
    with conn.cursor() as cur:
        for fixture_id, row in fixtures.items():
            print(f"\n--- Fixture {fixture_id} : {row['home']} - {row['away']} ---")

            cur.execute("""
                SELECT DISTINCT
                    m.id, m.match_date, m.competition,
                    ht.name, at.name, m.status
                FROM matches m
                JOIN teams ht ON ht.id = m.home_team_id
                JOIN teams at ON at.id = m.away_team_id
                WHERE ht.name ILIKE %s
                   OR at.name ILIKE %s
                ORDER BY m.match_date
            """, (f"%{row['home']}%", f"%{row['home']}%"))

            for match in cur.fetchall():
                print(match)

            cur.execute("""
                SELECT DISTINCT
                    m.id, m.match_date, m.competition,
                    ht.name, at.name, m.status
                FROM matches m
                JOIN teams ht ON ht.id = m.home_team_id
                JOIN teams at ON at.id = m.away_team_id
                WHERE ht.name ILIKE %s
                   OR at.name ILIKE %s
                ORDER BY m.match_date
            """, (f"%{row['away']}%", f"%{row['away']}%"))

            for match in cur.fetchall():
                print(match)
