
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "database" / "football.db"

PAIRS = [
    ("Juventus", "Juventus FC"),
    ("Hellas Verona", "Hellas Verona FC"),
    ("Real Madrid", "Real Madrid CF"),
    ("Real Valladolid", "Real Valladolid CF"),
]

with sqlite3.connect(DB) as conn:
    cursor = conn.cursor()

    print("\n===== DIAGNOSTIC ESPAGNE / ITALIE =====")

    for old_name, new_name in PAIRS:
        old = cursor.execute(
            "SELECT id FROM teams WHERE name = ?",
            (old_name,)
        ).fetchone()

        new = cursor.execute(
            "SELECT id FROM teams WHERE name = ?",
            (new_name,)
        ).fetchone()

        if not old or not new:
            print(f"\nPaire incomplète : {old_name} / {new_name}")
            continue

        print(f"\n--- {old_name} / {new_name} ---")

        for team_id, label in [
            (old[0], old_name),
            (new[0], new_name)
        ]:
            summary = cursor.execute("""
                SELECT COUNT(*), MIN(match_date), MAX(match_date)
                FROM matches
                WHERE (home_team_id = ? OR away_team_id = ?)
                  AND home_goals IS NOT NULL
                  AND away_goals IS NOT NULL
            """, (team_id, team_id)).fetchone()

            print(
                f"{label} : {summary[0]} matchs | "
                f"{summary[1]} au {summary[2]}"
            )

            recent = cursor.execute("""
                SELECT m.match_date, h.name,
                       m.home_goals, m.away_goals, a.name
                FROM matches m
                JOIN teams h ON h.id = m.home_team_id
                JOIN teams a ON a.id = m.away_team_id
                WHERE (m.home_team_id = ? OR m.away_team_id = ?)
                  AND m.home_goals IS NOT NULL
                  AND m.away_goals IS NOT NULL
                ORDER BY m.match_date DESC, m.id DESC
                LIMIT 3
            """, (team_id, team_id)).fetchall()

            for date, home, hg, ag, away in recent:
                print(f"  {date} | {home} {hg}-{ag} {away}")

    print("\n===== FIN DU DIAGNOSTIC =====")
