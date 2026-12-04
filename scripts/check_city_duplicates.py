
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "database" / "football.db"

OLD_ID = 20
NEW_ID = 14496

with sqlite3.connect(DB) as conn:
    rows = conn.execute("""
        SELECT
            competition,
            match_date,
            CASE
                WHEN home_team_id = ? THEN ?
                ELSE home_team_id
            END AS home_id,
            CASE
                WHEN away_team_id = ? THEN ?
                ELSE away_team_id
            END AS away_id,
            home_goals,
            away_goals,
            COUNT(*) AS occurrences
        FROM matches
        WHERE home_team_id = ?
           OR away_team_id = ?
        GROUP BY competition, match_date, home_id, away_id,
                 home_goals, away_goals
        HAVING COUNT(*) > 1
        ORDER BY match_date
    """, (OLD_ID, NEW_ID, OLD_ID, NEW_ID, OLD_ID, OLD_ID)).fetchall()

    print("\n===== DOUBLONS POTENTIELS =====")
    print(f"Nombre de groupes en double : {len(rows)}")

    for row in rows:
        print(row)
