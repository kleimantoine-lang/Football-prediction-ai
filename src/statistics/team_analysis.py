
import sqlite3
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
DB = ROOT / "data" / "database" / "football.db"


def get_team_form(team_name, limit=10, competition=None):
    """
    Analyse les derniers matchs d'une équipe.
    Sépare les statistiques domicile et extérieur.
    """

    if limit < 1:
        raise ValueError("Le nombre de matchs doit être supérieur à zéro.")

    with sqlite3.connect(DB) as conn:

        # 1. Recherche de l'équipe
        exact = conn.execute(
            """
            SELECT id, name
            FROM teams
            WHERE name = ? COLLATE NOCASE
            """,
            (team_name,)
        ).fetchone()

        if exact:
            team = exact
        else:
            possibilities = conn.execute(
                """
                SELECT id, name
                FROM teams
                WHERE name LIKE ? COLLATE NOCASE
                ORDER BY name
                """,
                (f"%{team_name}%",)
            ).fetchall()

            if not possibilities:
                raise ValueError(f"Équipe introuvable : {team_name}")

            if len(possibilities) > 1:
                names = ", ".join(row[1] for row in possibilities)
                raise ValueError(
                    f"Recherche ambiguë. Plusieurs équipes trouvées : {names}"
                )

            team = possibilities[0]

        team_id, official_name = team

        # 2. Récupération des derniers matchs
        query = """
            SELECT
                m.match_date,
                m.competition,
                h.name,
                a.name,
                m.home_goals,
                m.away_goals
            FROM matches m
            JOIN teams h ON h.id = m.home_team_id
            JOIN teams a ON a.id = m.away_team_id
            WHERE
                (m.home_team_id = ? OR m.away_team_id = ?)
                AND m.home_goals IS NOT NULL
                AND m.away_goals IS NOT NULL
        """

        params = [team_id, team_id]

        if competition:
            query += " AND m.competition = ?"
            params.append(competition)

        query += """
            ORDER BY m.match_date DESC, m.id DESC
            LIMIT ?
        """
        params.append(limit)

        matches = conn.execute(query, params).fetchall()

    if not matches:
        raise ValueError(f"Aucun match trouvé pour {official_name}")

    # 3. Initialisation des statistiques
    stats = {
        "team": official_name,
        "matches": len(matches),
        "wins": 0,
        "draws": 0,
        "losses": 0,
        "points": 0,
        "goals_for": 0,
        "goals_against": 0,

        "home_matches": 0,
        "away_matches": 0,
        "home_wins": 0,
        "away_wins": 0,

        "home_goals_for": 0,
        "home_goals_against": 0,
        "away_goals_for": 0,
        "away_goals_against": 0,

        "recent_matches": []
    }

    # 4. Analyse des matchs
    for date, league, home, away, hg, ag in matches:

        is_home = home == official_name

        if is_home:
            gf, ga = hg, ag
            stats["home_matches"] += 1
            stats["home_goals_for"] += gf
            stats["home_goals_against"] += ga
        else:
            gf, ga = ag, hg
            stats["away_matches"] += 1
            stats["away_goals_for"] += gf
            stats["away_goals_against"] += ga

        stats["goals_for"] += gf
        stats["goals_against"] += ga

        if gf > ga:
            result = "V"
            stats["wins"] += 1
            stats["points"] += 3

            if is_home:
                stats["home_wins"] += 1
            else:
                stats["away_wins"] += 1

        elif gf == ga:
            result = "N"
            stats["draws"] += 1
            stats["points"] += 1

        else:
            result = "D"
            stats["losses"] += 1

        stats["recent_matches"].append({
            "date": date,
            "competition": league,
            "home_team": home,
            "away_team": away,
            "home_goals": hg,
            "away_goals": ag,
            "result": result,
            "goals_for": gf,
            "goals_against": ga,
            "venue": "home" if is_home else "away"
        })

    # 5. Statistiques générales
    total = stats["matches"]

    stats["avg_goals_for"] = round(
        stats["goals_for"] / total, 2
    )
    stats["avg_goals_against"] = round(
        stats["goals_against"] / total, 2
    )

    stats["win_rate"] = round(
        stats["wins"] / total * 100, 1
    )
    stats["draw_rate"] = round(
        stats["draws"] / total * 100, 1
    )
    stats["loss_rate"] = round(
        stats["losses"] / total * 100, 1
    )

    # 6. Statistiques à domicile
    if stats["home_matches"] > 0:
        n = stats["home_matches"]

        stats["home_avg_goals_for"] = round(
            stats["home_goals_for"] / n, 2
        )
        stats["home_avg_goals_against"] = round(
            stats["home_goals_against"] / n, 2
        )
        stats["home_win_rate"] = round(
            stats["home_wins"] / n * 100, 1
        )
    else:
        stats["home_avg_goals_for"] = 0
        stats["home_avg_goals_against"] = 0
        stats["home_win_rate"] = 0

    # 7. Statistiques à l'extérieur
    if stats["away_matches"] > 0:
        n = stats["away_matches"]

        stats["away_avg_goals_for"] = round(
            stats["away_goals_for"] / n, 2
        )
        stats["away_avg_goals_against"] = round(
            stats["away_goals_against"] / n, 2
        )
        stats["away_win_rate"] = round(
            stats["away_wins"] / n * 100, 1
        )
    else:
        stats["away_avg_goals_for"] = 0
        stats["away_avg_goals_against"] = 0
        stats["away_win_rate"] = 0

    return stats


def display_team_form(stats):
    """Affiche les statistiques dans le terminal."""

    print(f"\n========== FORME DE {stats['team'].upper()} ==========")

    print("\n--- DERNIERS MATCHS ---")

    for match in stats["recent_matches"]:
        print(
            f"{match['date']} | "
            f"{match['home_team']} "
            f"{match['home_goals']}-{match['away_goals']} "
            f"{match['away_team']} | "
            f"{match['result']}"
        )

    print("\n--- BILAN GÉNÉRAL ---")
    print(f"Matchs analysés : {stats['matches']}")
    print(f"Victoires : {stats['wins']}")
    print(f"Nuls : {stats['draws']}")
    print(f"Défaites : {stats['losses']}")
    print(f"Points : {stats['points']}/{stats['matches'] * 3}")
    print(f"Taux de victoire : {stats['win_rate']} %")
    print(f"Buts marqués : {stats['goals_for']}")
    print(f"Buts encaissés : {stats['goals_against']}")
    print(f"Moyenne buts marqués : {stats['avg_goals_for']}")
    print(f"Moyenne buts encaissés : {stats['avg_goals_against']}")

    print("\n--- À DOMICILE ---")
    print(f"Matchs : {stats['home_matches']}")
    print(f"Moyenne buts marqués : {stats['home_avg_goals_for']}")
    print(f"Moyenne buts encaissés : {stats['home_avg_goals_against']}")
    print(f"Taux de victoire : {stats['home_win_rate']} %")

    print("\n--- À L'EXTÉRIEUR ---")
    print(f"Matchs : {stats['away_matches']}")
    print(f"Moyenne buts marqués : {stats['away_avg_goals_for']}")
    print(f"Moyenne buts encaissés : {stats['away_avg_goals_against']}")
    print(f"Taux de victoire : {stats['away_win_rate']} %")

    print("\n============================================")


if __name__ == "__main__":
    try:
        result = get_team_form("Arsenal", limit=10)
        display_team_form(result)

    except ValueError as error:
        print(f"Erreur : {error}")
