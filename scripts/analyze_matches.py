
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "database" / "football.db"


def analyze_matches():
    with sqlite3.connect(DB) as conn:

        query = """
        SELECT
            competition,
            COUNT(*) AS total_matches,

            AVG(home_goals + away_goals) AS avg_goals,

            AVG(
                CASE WHEN home_goals + away_goals >= 2
                THEN 1.0 ELSE 0.0 END
            ) * 100 AS over_15,

            AVG(
                CASE WHEN home_goals + away_goals >= 3
                THEN 1.0 ELSE 0.0 END
            ) * 100 AS over_25,

            AVG(
                CASE WHEN home_goals + away_goals >= 4
                THEN 1.0 ELSE 0.0 END
            ) * 100 AS over_35,

            AVG(
                CASE WHEN home_goals > 0 AND away_goals > 0
                THEN 1.0 ELSE 0.0 END
            ) * 100 AS btts

        FROM matches

        WHERE home_goals IS NOT NULL
        AND away_goals IS NOT NULL

        GROUP BY competition
        ORDER BY competition
        """

        results = conn.execute(query).fetchall()

        print("\n===== ANALYSE STATISTIQUE FOOTBALL =====")

        for row in results:
            league, total, goals, over15, over25, over35, btts = row

            print(f"\n{league}")
            print(f"Matchs analysés : {total}")
            print(f"Moyenne de buts : {goals:.2f}")
            print(f"Over 1.5 : {over15:.1f}%")
            print(f"Over 2.5 : {over25:.1f}%")
            print(f"Over 3.5 : {over35:.1f}%")
            print(f"BTTS : {btts:.1f}%")


if __name__ == "__main__":
    analyze_matches()
