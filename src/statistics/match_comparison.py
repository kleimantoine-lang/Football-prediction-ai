
import sqlite3
import math
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
DB = ROOT / "data" / "database" / "football.db"

RECENT_MATCHES = 10
MIN_RECENT_MATCHES = 5
MIN_VENUE_MATCHES = 3
MAX_GOALS = 15


def get_team(cursor, name):
    """Recherche une équipe sans accepter les correspondances ambiguës."""

    row = cursor.execute(
        """
        SELECT id, name
        FROM teams
        WHERE name = ? COLLATE NOCASE
        """,
        (name,)
    ).fetchone()

    if row:
        return row

    rows = cursor.execute(
        """
        SELECT id, name
        FROM teams
        WHERE name LIKE ? COLLATE NOCASE
        ORDER BY name
        """,
        (f"%{name}%",)
    ).fetchall()

    if not rows:
        raise ValueError(f"Équipe introuvable : {name}")

    if len(rows) > 1:
        choices = ", ".join(row[1] for row in rows)
        raise ValueError(
            f"Recherche ambiguë pour '{name}' : {choices}"
        )

    return rows[0]


def get_recent_matches(cursor, team_id, competition, limit=10, venue=None):
    """Récupère les derniers matchs d'une équipe."""

    query = """
        SELECT
            m.match_date,
            m.home_goals,
            m.away_goals,
            m.home_team_id,
            m.away_team_id
        FROM matches m
        WHERE
            (m.home_team_id = ? OR m.away_team_id = ?)
            AND m.competition = ?
            AND m.home_goals IS NOT NULL
            AND m.away_goals IS NOT NULL
    """

    params = [team_id, team_id, competition]

    if venue == "home":
        query += " AND m.home_team_id = ?"
        params.append(team_id)

    elif venue == "away":
        query += " AND m.away_team_id = ?"
        params.append(team_id)

    query += """
        ORDER BY m.match_date DESC, m.id DESC
        LIMIT ?
    """

    params.append(limit)

    return cursor.execute(query, params).fetchall()


def team_statistics(matches, team_id):
    """Calcule les moyennes de buts d'une équipe."""

    if not matches:
        return None

    goals_scored = []
    goals_conceded = []

    for date, hg, ag, home_id, away_id in matches:

        if home_id == team_id:
            goals_scored.append(hg)
            goals_conceded.append(ag)

        else:
            goals_scored.append(ag)
            goals_conceded.append(hg)

    total = len(matches)

    return {
        "matches": total,
        "scored": sum(goals_scored) / total,
        "conceded": sum(goals_conceded) / total
    }


def get_league_averages(cursor, competition):
    """Calcule les moyennes de buts du championnat."""

    result = cursor.execute(
        """
        SELECT
            AVG(home_goals),
            AVG(away_goals),
            COUNT(*)
        FROM matches
        WHERE competition = ?
          AND home_goals IS NOT NULL
          AND away_goals IS NOT NULL
        """,
        (competition,)
    ).fetchone()

    avg_home, avg_away, total = result

    if not avg_home or not avg_away or total == 0:
        raise ValueError(
            f"Moyennes indisponibles pour {competition}"
        )

    return {
        "home": avg_home,
        "away": avg_away,
        "matches": total
    }


def poisson_probability(lam, goals):
    """Probabilité de marquer un nombre donné de buts."""

    return (
        math.exp(-lam)
        * (lam ** goals)
        / math.factorial(goals)
    )


def calculate_probabilities(lambda_home, lambda_away):
    """Calcule les probabilités de scores, Over/Under et BTTS."""

    home_probs = [
        poisson_probability(lambda_home, goals)
        for goals in range(MAX_GOALS + 1)
    ]

    away_probs = [
        poisson_probability(lambda_away, goals)
        for goals in range(MAX_GOALS + 1)
    ]

    score_probs = []

    for home_goals in range(MAX_GOALS + 1):
        for away_goals in range(MAX_GOALS + 1):

            probability = (
                home_probs[home_goals]
                * away_probs[away_goals]
            )

            score_probs.append(
                (home_goals, away_goals, probability)
            )

    # Normalisation de la distribution tronquée
    total_probability = sum(
        probability
        for _, _, probability in score_probs
    )

    score_probs = [
        (home, away, probability / total_probability)
        for home, away, probability in score_probs
    ]

    # Over / Under
    over_under = {}

    for line in (1.5, 2.5, 3.5, 4.5):

        over_probability = sum(
            probability
            for home, away, probability in score_probs
            if home + away > line
        )

        over_under[line] = {
            "over": over_probability,
            "under": 1 - over_probability
        }

    # BTTS
    btts_yes = sum(
        probability
        for home, away, probability in score_probs
        if home > 0 and away > 0
    )

    # Chaque équipe marque
    home_scores = sum(
        probability
        for home, away, probability in score_probs
        if home > 0
    )

    away_scores = sum(
        probability
        for home, away, probability in score_probs
        if away > 0
    )

    # Top 5 des scores exacts
    best_scores = sorted(
        score_probs,
        key=lambda item: item[2],
        reverse=True
    )[:5]

    return {
        "over_under": over_under,
        "btts_yes": btts_yes,
        "btts_no": 1 - btts_yes,
        "home_scores": home_scores,
        "away_scores": away_scores,
        "best_scores": best_scores
    }


def compare_teams(home_name, away_name, competition):
    """Compare deux équipes dans un championnat précis."""

    if not competition or not competition.strip():
        raise ValueError("Le championnat doit être renseigné.")

    if home_name.strip().casefold() == away_name.strip().casefold():
        raise ValueError("Les deux équipes doivent être différentes.")

    with sqlite3.connect(DB) as conn:

        cursor = conn.cursor()

        # 1. Identification des équipes
        home_id, home = get_team(cursor, home_name)
        away_id, away = get_team(cursor, away_name)

        if home_id == away_id:
            raise ValueError(
                "Les deux noms correspondent à la même équipe."
            )

        # 2. Vérification de la présence dans le championnat
        league_averages = get_league_averages(
            cursor, competition
        )

        # 3. Récupération des matchs
        home_recent_matches = get_recent_matches(
            cursor, home_id, competition, RECENT_MATCHES
        )

        away_recent_matches = get_recent_matches(
            cursor, away_id, competition, RECENT_MATCHES
        )

        home_home_matches = get_recent_matches(
            cursor, home_id, competition,
            RECENT_MATCHES, venue="home"
        )

        away_away_matches = get_recent_matches(
            cursor, away_id, competition,
            RECENT_MATCHES, venue="away"
        )

        # 4. Statistiques
        home_recent = team_statistics(
            home_recent_matches, home_id
        )

        away_recent = team_statistics(
            away_recent_matches, away_id
        )

        home_home = team_statistics(
            home_home_matches, home_id
        )

        away_away = team_statistics(
            away_away_matches, away_id
        )

        # 5. Contrôle de la quantité de données
        if not home_recent or not away_recent:
            raise ValueError(
                "Historique insuffisant dans ce championnat."
            )

        if home_recent["matches"] < MIN_RECENT_MATCHES:
            raise ValueError(
                f"Pas assez de matchs récents pour {home}."
            )

        if away_recent["matches"] < MIN_RECENT_MATCHES:
            raise ValueError(
                f"Pas assez de matchs récents pour {away}."
            )

        if not home_home or home_home["matches"] < MIN_VENUE_MATCHES:
            raise ValueError(
                f"Pas assez de matchs à domicile pour {home}."
            )

        if not away_away or away_away["matches"] < MIN_VENUE_MATCHES:
            raise ValueError(
                f"Pas assez de matchs à l'extérieur pour {away}."
            )

        # 6. Calcul des forces offensives et défensives
        # Pondération : 60 % situation domicile/extérieur,
        # 40 % forme générale.

        home_attack = (
            0.6 * home_home["scored"]
            + 0.4 * home_recent["scored"]
        )

        away_defence = (
            0.6 * away_away["conceded"]
            + 0.4 * away_recent["conceded"]
        )

        away_attack = (
            0.6 * away_away["scored"]
            + 0.4 * away_recent["scored"]
        )

        home_defence = (
            0.6 * home_home["conceded"]
            + 0.4 * home_recent["conceded"]
        )

        # 7. Buts attendus selon les moyennes du championnat
        lambda_home = (
            home_attack
            * away_defence
            / league_averages["home"]
        )

        lambda_away = (
            away_attack
            * home_defence
            / league_averages["away"]
        )

        # 8. Calcul des probabilités
        probabilities = calculate_probabilities(
            lambda_home,
            lambda_away
        )

    # 9. Affichage
    print("\n========== FOOTBALL AI ==========")

    print(f"\nChampionnat : {competition}")
    print(f"{home} VS {away}")

    print("\n--- DONNÉES UTILISÉES ---")
    print(
        f"{home} : {home_recent['matches']} matchs récents"
    )
    print(
        f"{home} à domicile : {home_home['matches']} matchs"
    )
    print(
        f"{away} : {away_recent['matches']} matchs récents"
    )
    print(
        f"{away} à l'extérieur : {away_away['matches']} matchs"
    )

    print("\n--- BUTS ATTENDUS ---")
    print(f"{home} : {lambda_home:.2f}")
    print(f"{away} : {lambda_away:.2f}")
    print(f"Total : {lambda_home + lambda_away:.2f}")

    print("\n--- OVER / UNDER ---")

    for line, values in probabilities["over_under"].items():
        print(
            f"Over {line} : {values['over'] * 100:.1f}%"
        )
        print(
            f"Under {line} : {values['under'] * 100:.1f}%"
        )

    print("\n--- BTTS ---")
    print(
        f"Oui : {probabilities['btts_yes'] * 100:.1f}%"
    )
    print(
        f"Non : {probabilities['btts_no'] * 100:.1f}%"
    )

    print("\n--- CHAQUE ÉQUIPE MARQUE ---")
    print(
        f"{home} : {probabilities['home_scores'] * 100:.1f}%"
    )
    print(
        f"{away} : {probabilities['away_scores'] * 100:.1f}%"
    )

    print("\n--- TOP 5 SCORES EXACTS ---")

    for home_goals, away_goals, probability in probabilities["best_scores"]:
        print(
            f"{home_goals} - {away_goals} : "
            f"{probability * 100:.2f}%"
        )

    print("\n=================================")

    return {
        "home_team": home,
        "away_team": away,
        "competition": competition,
        "lambda_home": lambda_home,
        "lambda_away": lambda_away,
        "probabilities": probabilities
    }


if __name__ == "__main__":

    try:
        compare_teams(
            "Arsenal",
            "Manchester City",
            competition="Premier League"
        )

    except ValueError as error:
        print(f"\nErreur : {error}")
