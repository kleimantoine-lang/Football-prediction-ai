
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "database" / "football.db"

conn = sqlite3.connect(DB)
cursor = conn.cursor()

for competition in ["Liga", "Serie A"]:
    print(f"\n========== {competition} ==========")

    rows = cursor.execute("""
        SELECT
            m.match_date,
            h.name,
            a.name,
            m.home_goals,
            m.away_goals
        FROM matches m
        JOIN teams h ON h.id = m.home_team_id
        JOIN teams a ON a.id = m.away_team_id
        WHERE m.competition = ?
          AND m.match_date BETWEEN '2020-07-01' AND '2020-08-31'
        ORDER BY m.match_date
    """, (competition,)).fetchall()

    for date, home, away, hg, ag in rows:
        print(f"{date} | {home} {hg}-{ag} {away}")

    print(f"\nTotal : {len(rows)} matchs")

conn.close()
