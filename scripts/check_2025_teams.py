
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "database" / "football.db"

conn = sqlite3.connect(DB)
cursor = conn.cursor()

for competition in ["Liga", "Serie A"]:
    print(f"\n========== {competition} 2024-2025 ==========")

    rows = cursor.execute("""
        SELECT
            t.name,
            COUNT(*) AS matches_played
        FROM matches m
        JOIN teams t
          ON t.id = m.home_team_id OR t.id = m.away_team_id
        WHERE m.competition = ?
          AND m.match_date BETWEEN '2024-07-01' AND '2025-06-30'
        GROUP BY t.id, t.name
        ORDER BY matches_played, t.name
    """, (competition,)).fetchall()

    for name, count in rows:
        print(f"{name} : {count} matchs")

    print(f"\nNombre d'équipes : {len(rows)}")

conn.close()
