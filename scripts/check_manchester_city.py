
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "database" / "football.db"

with sqlite3.connect(DB) as conn:
    cursor = conn.cursor()

    teams = cursor.execute("""
        SELECT
            t.id,
            t.name,
            COUNT(m.id),
            MAX(m.match_date)
        FROM teams t
        LEFT JOIN matches m
            ON (m.home_team_id = t.id OR m.away_team_id = t.id)
            AND m.home_goals IS NOT NULL
            AND m.away_goals IS NOT NULL
        WHERE t.name LIKE '%Manchester City%'
        GROUP BY t.id, t.name
        ORDER BY MAX(m.match_date) DESC
    """).fetchall()

    print("\n===== ÉQUIPES MANCHESTER CITY =====")

    for team_id, name, total, latest in teams:
        print(f"\nID : {team_id}")
        print(f"Nom : {name}")
        print(f"Nombre de matchs : {total}")
        print(f"Dernier match : {latest}")

        matches = cursor.execute("""
            SELECT
                m.match_date,
                h.name,
                m.home_goals,
                m.away_goals,
                a.name
            FROM matches m
            JOIN teams h ON h.id = m.home_team_id
            JOIN teams a ON a.id = m.away_team_id
            WHERE (m.home_team_id = ? OR m.away_team_id = ?)
              AND m.home_goals IS NOT NULL
              AND m.away_goals IS NOT NULL
            ORDER BY m.match_date DESC, m.id DESC
            LIMIT 5
        """, (team_id, team_id)).fetchall()

        print("Derniers matchs :")
        for date, home, hg, ag, away in matches:
            print(f"{date} | {home} {hg}-{ag} {away}")
