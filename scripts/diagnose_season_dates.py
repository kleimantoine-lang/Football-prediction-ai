
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "database" / "football.db"

conn = sqlite3.connect(DB)
cursor = conn.cursor()

competitions = ["Liga", "Serie A"]

for competition in competitions:
    print(f"\n========== {competition} ==========")

    print("\n--- Matchs entre juin et septembre 2020 ---")

    rows = cursor.execute("""
        SELECT match_date, COUNT(*)
        FROM matches
        WHERE competition = ?
          AND match_date BETWEEN '2020-06-01' AND '2020-09-30'
        GROUP BY match_date
        ORDER BY match_date
    """, (competition,)).fetchall()

    for date, count in rows:
        print(f"{date} : {count} matchs")

    print("\n--- Matchs entre mai et août 2025 ---")

    rows = cursor.execute("""
        SELECT match_date, COUNT(*)
        FROM matches
        WHERE competition = ?
          AND match_date BETWEEN '2025-05-01' AND '2025-08-31'
        GROUP BY match_date
        ORDER BY match_date
    """, (competition,)).fetchall()

    for date, count in rows:
        print(f"{date} : {count} matchs")

conn.close()
