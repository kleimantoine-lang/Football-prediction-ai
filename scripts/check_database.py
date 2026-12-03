
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "database" / "football.db"

with sqlite3.connect(DB) as conn:
    cursor = conn.cursor()

    total = cursor.execute(
        "SELECT COUNT(*) FROM matches"
    ).fetchone()[0]

    teams = cursor.execute(
        "SELECT COUNT(*) FROM teams"
    ).fetchone()[0]

    print("\n===== FOOTBALL PREDICTION AI =====")
    print(f"Total des matchs : {total}")
    print(f"Nombre d'équipes : {teams}")

    print("\n===== MATCHS PAR CHAMPIONNAT =====")

    rows = cursor.execute("""
        SELECT competition, COUNT(*)
        FROM matches
        GROUP BY competition
        ORDER BY competition
    """).fetchall()

    for league, count in rows:
        print(f"{league}: {count} matchs")

    print("\n===== DERNIERS MATCHS ENREGISTRÉS =====")

    rows = cursor.execute("""
        SELECT match_date, competition,
               home_goals, away_goals
        FROM matches
        ORDER BY match_date DESC
        LIMIT 5
    """).fetchall()

    for match in rows:
        print(match)
