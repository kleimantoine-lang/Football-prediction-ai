
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "database" / "football.db"

# Paires détectées pendant notre audit.
PAIRS = [
    ("Aston Villa", "Aston Villa FC"),
    ("Brighton & Hove Albion", "Brighton & Hove Albion FC"),
    ("Crystal Palace", "Crystal Palace FC"),
    ("Leicester City", "Leicester City FC"),
    ("Manchester United", "Manchester United FC"),
    ("Newcastle United", "Newcastle United FC"),
    ("Norwich City", "Norwich City FC"),
    ("Sheffield United", "Sheffield United FC"),
    ("Tottenham Hotspur", "Tottenham Hotspur FC"),
    ("West Bromwich Albion", "West Bromwich Albion FC"),
    ("West Ham United", "West Ham United FC"),
    ("Wolverhampton Wanderers", "Wolverhampton Wanderers FC"),
]

with sqlite3.connect(DB) as conn:
    cursor = conn.cursor()

    print("\n===== DIAGNOSTIC DES CLUBS ANGLAIS =====")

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

        old_id = old[0]
        new_id = new[0]

        print(f"\n--- {old_name} / {new_name} ---")
        print(f"Ancien ID : {old_id} | Nouvel ID : {new_id}")

        for team_id, label in [
            (old_id, old_name),
            (new_id, new_name)
        ]:
            summary = cursor.execute("""
                SELECT
                    COUNT(*),
                    MIN(match_date),
                    MAX(match_date)
                FROM matches
                WHERE (home_team_id = ? OR away_team_id = ?)
                  AND competition = 'Premier League'
                  AND home_goals IS NOT NULL
                  AND away_goals IS NOT NULL
            """, (team_id, team_id)).fetchone()

            print(
                f"{label} : {summary[0]} matchs | "
                f"du {summary[1]} au {summary[2]}"
            )

            recent = cursor.execute("""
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
                  AND m.competition = 'Premier League'
                  AND m.home_goals IS NOT NULL
                  AND m.away_goals IS NOT NULL
                ORDER BY m.match_date DESC, m.id DESC
                LIMIT 3
            """, (team_id, team_id)).fetchall()

            for match in recent:
                print(
                    f"  {match[0]} | {match[1]} "
                    f"{match[2]}-{match[3]} {match[4]}"
                )

    print("\n===== FIN DU DIAGNOSTIC =====")
