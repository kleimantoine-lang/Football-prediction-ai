
import sqlite3
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DB = ROOT / "data" / "database" / "football.db"


def get_team_name(cursor, name):
    row = cursor.execute(
        "SELECT name FROM teams WHERE name LIKE ? COLLATE NOCASE LIMIT 1",
        (f"%{name}%",)
    ).fetchone()

    if not row:
        raise ValueError(f"Équipe introuvable : {name}")

    return row[0]


def get_recent_matches(cursor, team, limit=5, venue=None):
    query = """
        SELECT
            m.home_goals,
            m.away_goals,
            h.name,
            a.name
        FROM matches m
        JOIN teams h ON h.id = m.home_team_id
        JOIN teams a ON a.id = m.away_team_id
        WHERE (h.name = ? OR a.name = ?)
        AND m.home_goals IS NOT NULL
        AND m.away_goals IS NOT NULL
    """

    params = [team, team]

    if venue == "home":
        query += " AND h.name = ?"
        params.append(team)
    elif venue == "away":
        query += " AND a.name = ?"
        params.append(team)

    query += " ORDER BY m.match_date DESC, m.id DESC LIMIT ?"
    params.append(limit)

    return cursor.execute(query, params).fetchall()


def team_statistics(matches, team):
    if not matches:
        return None

    scored = []
    conceded = []

    for hg, ag, home, away in matches:
        if home == team:
            scored.append(hg)
            conceded.append(ag)
        else:
            scored.append(ag)
            conceded.append(hg)

    return {
        "matches": len(matches),
        "scored": sum(scored) / len(scored),
        "conceded": sum(conceded) / len(conceded)
    }


def poisson_probability(lam, goals):
    return math.exp(-lam) * (lam ** goals) / math.factorial(goals)


def compare_teams(home_name, away_name):
    with sqlite3.connect(DB) as conn:
        cursor = conn.cursor()

        home = get_team_name(cursor, home_name)
        away = get_team_name(cursor, away_name)

        home_recent = team_statistics(
            get_recent_matches(cursor, home), home
        )

        away_recent = team_statistics(
            get_recent_matches(cursor, away), away
        )

        home_home = team_statistics(
            get_recent_matches(cursor, home, venue="home"), home
        )

        away_away = team_statistics(
            get_recent_matches(cursor, away, venue="away"), away
        )

        if not all([home_recent, away_recent, home_home, away_away]):
            print("Pas assez de données pour comparer ces équipes.")
            return

        # Estimation initiale des buts attendus
        league_average = cursor.execute("""
            SELECT AVG(home_goals), AVG(away_goals)
            FROM matches
            WHERE home_goals IS NOT NULL
              AND away_goals IS NOT NULL
        """).fetchone()

        avg_home, avg_away = league_average

        # Combinaison forme récente et contexte domicile/extérieur
        lambda_home = (
            (home_recent["scored"] + home_home["scored"]) / 2
            * (away_recent["conceded"] + away_away["conceded"]) / 2
            / avg_home
        )

        lambda_away = (
            (away_recent["scored"] + away_away["scored"]) / 2
            * (home_recent["conceded"] + home_home["conceded"]) / 2
            / avg_away
        )

        # Distribution de Poisson de 0 à 10 buts
        home_probs = [
            poisson_probability(lambda_home, g)
            for g in range(11)
        ]

        away_probs = [
            poisson_probability(lambda_away, g)
            for g in range(11)
        ]

        score_probs = [
            (h, a, home_probs[h] * away_probs[a])
            for h in range(11)
            for a in range(11)
        ]

        over = {
            line: sum(
                p for h, a, p in score_probs if h + a > line
            )
            for line in (0, 1, 2, 3)
        }

        btts_yes = sum(
            p for h, a, p in score_probs if h > 0 and a > 0
        )

        home_scores = sum(home_probs[1:])
        away_scores = sum(away_probs[1:])

        best_score = max(score_probs, key=lambda x: x[2])

        print("\n===== COMPARATEUR FOOTBALL AI =====")
        print(f"\n{home} VS {away}")

        print("\n--- BUTS ATTENDUS ---")
        print(f"{home} : {lambda_home:.2f}")
        print(f"{away} : {lambda_away:.2f}")
        print(f"Total : {lambda_home + lambda_away:.2f}")

        print("\n--- OVER / UNDER ---")
        for line in (1, 2, 3):
            probability = over[line] * 100
            print(f"Over {line + 1}.5 : {probability:.1f}%")
            print(f"Under {line + 1}.5 : {100 - probability:.1f}%")

        print("\n--- BTTS ---")
        print(f"Oui : {btts_yes * 100:.1f}%")
        print(f"Non : {(1 - btts_yes) * 100:.1f}%")

        print("\n--- BUTS PAR ÉQUIPE ---")
        print(f"{home} marque : {home_scores * 100:.1f}%")
        print(f"{away} marque : {away_scores * 100:.1f}%")

        print("\n--- SCORE EXACT LE PLUS PROBABLE ---")
        print(
            f"{best_score[0]} - {best_score[1]} "
            f"({best_score[2] * 100:.1f}%)"
        )


if __name__ == "__main__":
    compare_teams("Arsenal", "Manchester City")
