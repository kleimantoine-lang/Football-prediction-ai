
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DB = ROOT / "data" / "database" / "football.db"


def get_team_form(team_name, limit=5):
    with sqlite3.connect(DB) as conn:

        # Recherche du nom officiel de l'équipe
        team_row = conn.execute(
            "SELECT name FROM teams WHERE name LIKE ? COLLATE NOCASE LIMIT 1",
            (f"%{team_name}%",)
        ).fetchone()

        if not team_row:
            print(f"Aucune équipe trouvée contenant : {team_name}")
            return

        team_name = team_row[0]
        print(f"Équipe trouvée : {team_name}")

        query = """
            SELECT
                m.match_date,
                m.competition,
                h.name AS home_team,
                a.name AS away_team,
                m.home_goals,
                m.away_goals
            FROM matches m
            JOIN teams h ON h.id = m.home_team_id
            JOIN teams a ON a.id = m.away_team_id
            WHERE (h.name = ? OR a.name = ?)
            AND m.home_goals IS NOT NULL
            AND m.away_goals IS NOT NULL
            ORDER BY m.match_date DESC, m.id DESC
            LIMIT ?
            """

        matches = conn.execute(
            query, (team_name, team_name, limit)
        ).fetchall()

    if not matches:
        print(f"Aucun match trouvé pour {team_name}")
        return

    points = 0
    goals_for = 0
    goals_against = 0
    wins = 0
    draws = 0
    losses = 0

    print(f"\n===== FORME DE {team_name.upper()} =====")

    for match in matches:
        date, league, home, away, hg, ag = match

        if home == team_name:
            gf, ga = hg, ag
        else:
            gf, ga = ag, hg

        goals_for += gf
        goals_against += ga

        if gf > ga:
            result = "V"
            points += 3
            wins += 1
        elif gf == ga:
            result = "N"
            points += 1
            draws += 1
        else:
            result = "D"
            losses += 1

        print(f"{date} | {home} {hg}-{ag} {away} | {result}")

    total = len(matches)

    print("\n----- BILAN -----")
    print(f"Matchs analysés : {total}")
    print(f"Victoires : {wins}")
    print(f"Nuls : {draws}")
    print(f"Défaites : {losses}")
    print(f"Points : {points}/{total * 3}")
    print(f"Buts marqués : {goals_for}")
    print(f"Buts encaissés : {goals_against}")
    print(f"Moyenne buts marqués : {goals_for / total:.2f}")
    print(f"Moyenne buts encaissés : {goals_against / total:.2f}")


if __name__ == "__main__":
    get_team_form("Arsenal", 5)
