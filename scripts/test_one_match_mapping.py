import sys
import json
from pathlib import Path
from datetime import datetime

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.database.postgres import postgres_connection

path = ROOT / "data" / "player_data_audit" / "player_match_stats.jsonl"

with path.open(encoding="utf-8") as f:
    sample = json.loads(next(f))

match_date = datetime.fromisoformat(sample["date"]).date()
competition = sample["league"]
home = sample["home"]
away = sample["away"]

print("=== MATCH API-FOOTBALL ===")
print(f"Date : {match_date}")
print(f"Compétition : {competition}")
print(f"Domicile : {home}")
print(f"Extérieur : {away}")

with postgres_connection() as conn:
    with conn.cursor() as cur:
        cur.execute("""
            SELECT
                m.id,
                m.match_date,
                m.competition,
                ht.name AS home_team,
                at.name AS away_team
            FROM matches m
            JOIN teams ht ON ht.id = m.home_team_id
            JOIN teams at ON at.id = m.away_team_id
            WHERE m.match_date = %s
              AND LOWER(TRIM(m.competition)) = LOWER(TRIM(%s))
        """, (match_date, competition))

        results = cur.fetchall()

print("\n=== MATCHS POSTGRESQL CANDIDATS ===")
print("Nombre de candidats :", len(results))

for row in results:
    print({
        "id": row[0],
        "date": str(row[1]),
        "competition": row[2],
        "domicile": row[3],
        "extérieur": row[4],
        "noms_identiques": (
            row[3].strip().casefold() == home.strip().casefold()
            and row[4].strip().casefold() == away.strip().casefold()
        )
    })
