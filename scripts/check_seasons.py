
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "database" / "football.db"

conn = sqlite3.connect(DB)
cursor = conn.cursor()

print("\n========== ANALYSE DES SAISONS ==========\n")

competitions = cursor.execute("""
    SELECT DISTINCT competition
    FROM matches
    ORDER BY competition
""").fetchall()

for (competition,) in competitions:
    print(f"\n--- {competition} ---")

    seasons = cursor.execute("""
        SELECT
            CASE
                WHEN competition IN ('Liga', 'Serie A')
                     AND match_date BETWEEN '2020-07-01' AND '2020-08-02'
                THEN 2019

                WHEN CAST(strftime('%m', match_date) AS INTEGER) >= 7
                THEN CAST(strftime('%Y', match_date) AS INTEGER)

                ELSE CAST(strftime('%Y', match_date) AS INTEGER) - 1
            END AS season_start,
            COUNT(*) AS total,
            MIN(match_date),
            MAX(match_date)
        FROM matches
        WHERE competition = ?
        GROUP BY season_start
        ORDER BY season_start
    """, (competition,)).fetchall()

    for start, total, first_date, last_date in seasons:
        print(
            f"{start}-{start + 1} : {total} matchs "
            f"({first_date} au {last_date})"
        )

    print(f"TOTAL : {sum(row[1] for row in seasons)} matchs")

print("\n========== FIN DE L'ANALYSE ==========")

conn.close()
