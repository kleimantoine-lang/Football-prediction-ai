
import sqlite3
import math
from collections import defaultdict

DB_PATH = "data/database/football.db"

SEASON_START = "2024-07-01"
SEASON_END = "2025-07-01"
FORM_LIMIT = 10

MARKETS = {
    "Over 1.5": lambda h, a: int(h + a >= 2),
    "Over 2.5": lambda h, a: int(h + a >= 3),
    "Over 3.5": lambda h, a: int(h + a >= 4),
    "BTTS Oui": lambda h, a: int(h > 0 and a > 0),
}


def poisson_probability(goals, expected):
    return (
        math.exp(-expected)
        * expected ** goals
        / math.factorial(goals)
    )


def poisson_over_probability(expected_total, line):
    probability = sum(
        poisson_probability(g, expected_total)
        for g in range(line + 1)
    )
    return max(0.0, min(1.0, 1 - probability))


def poisson_btts_probability(home_xg, away_xg):
    home_scores = 1 - math.exp(-home_xg)
    away_scores = 1 - math.exp(-away_xg)
    return home_scores * away_scores


def brier_score(predictions):
    return sum(
        (probability - outcome) ** 2
        for probability, outcome in predictions
    ) / len(predictions)


def log_loss(predictions):
    epsilon = 1e-15
    total = 0

    for probability, outcome in predictions:
        probability = max(epsilon, min(1 - epsilon, probability))

        total -= (
            outcome * math.log(probability)
            + (1 - outcome) * math.log(1 - probability)
        )

    return total / len(predictions)


def get_matches(connection):
    cursor = connection.cursor()

    cursor.execute("""
        SELECT
            m.id,
            m.competition,
            m.match_date,
            m.home_team_id,
            m.away_team_id,
            m.home_goals,
            m.away_goals
        FROM matches m
        WHERE m.match_date >= ?
          AND m.match_date < ?
          AND m.home_goals IS NOT NULL
          AND m.away_goals IS NOT NULL
        ORDER BY m.match_date
    """, (SEASON_START, SEASON_END))

    return cursor.fetchall()


def get_previous_matches(connection, team_id, date, competition):
    cursor = connection.cursor()

    cursor.execute("""
        SELECT
            match_date,
            home_team_id,
            away_team_id,
            home_goals,
            away_goals
        FROM matches
        WHERE competition = ?
          AND match_date < ?
          AND (home_team_id = ? OR away_team_id = ?)
          AND home_goals IS NOT NULL
          AND away_goals IS NOT NULL
        ORDER BY match_date DESC, id DESC
        LIMIT ?
    """, (competition, date, team_id, team_id, FORM_LIMIT))

    return cursor.fetchall()


def get_league_history(connection, competition, date):
    cursor = connection.cursor()

    cursor.execute("""
        SELECT home_goals, away_goals
        FROM matches
        WHERE competition = ?
          AND match_date < ?
          AND home_goals IS NOT NULL
          AND away_goals IS NOT NULL
    """, (competition, date))

    return cursor.fetchall()


def get_team_stats(matches, team_id):
    scored = []
    conceded = []

    for _, home_id, away_id, home_goals, away_goals in matches:
        if home_id == team_id:
            scored.append(home_goals)
            conceded.append(away_goals)
        else:
            scored.append(away_goals)
            conceded.append(home_goals)

    if not scored:
        return None

    return {
        "scored": sum(scored) / len(scored),
        "conceded": sum(conceded) / len(conceded),
    }


def calculate_model_probabilities(
    connection, competition, date, home_id, away_id
):
    home_matches = get_previous_matches(
        connection, home_id, date, competition
    )
    away_matches = get_previous_matches(
        connection, away_id, date, competition
    )

    home_stats = get_team_stats(home_matches, home_id)
    away_stats = get_team_stats(away_matches, away_id)

    if home_stats is None or away_stats is None:
        return None

    league_matches = get_league_history(
        connection, competition, date
    )

    if len(league_matches) < 30:
        return None

    league_home = sum(m[0] for m in league_matches) / len(league_matches)
    league_away = sum(m[1] for m in league_matches) / len(league_matches)

    if league_home <= 0 or league_away <= 0:
        return None

    home_recent = home_matches[:FORM_LIMIT]
    away_recent = away_matches[:FORM_LIMIT]

    home_venue = [
        m for m in home_recent if m[1] == home_id
    ]
    away_venue = [
        m for m in away_recent if m[2] == away_id
    ]

    home_venue_stats = get_team_stats(home_venue, home_id)
    away_venue_stats = get_team_stats(away_venue, away_id)

    if (
        len(home_matches) < 5
        or len(away_matches) < 5
        or len(home_venue) < 3
        or len(away_venue) < 3
        or home_venue_stats is None
        or away_venue_stats is None
    ):
        return None

    home_xg_general = (
        home_stats["scored"] + away_stats["conceded"]
    ) / 2

    away_xg_general = (
        away_stats["scored"] + home_stats["conceded"]
    ) / 2

    home_xg_venue = (
        home_venue_stats["scored"] + away_venue_stats["conceded"]
    ) / 2

    away_xg_venue = (
        away_venue_stats["scored"] + home_venue_stats["conceded"]
    ) / 2

    home_xg = (
        0.60 * home_xg_venue
        + 0.40 * home_xg_general
    )

    away_xg = (
        0.60 * away_xg_venue
        + 0.40 * away_xg_general
    )

    home_xg *= league_home / ((league_home + league_away) / 2)
    away_xg *= league_away / ((league_home + league_away) / 2)

    total_xg = home_xg + away_xg

    return {
        "Over 1.5": poisson_over_probability(total_xg, 1),
        "Over 2.5": poisson_over_probability(total_xg, 2),
        "Over 3.5": poisson_over_probability(total_xg, 3),
        "BTTS Oui": poisson_btts_probability(home_xg, away_xg),
    }


def calculate_baseline_probabilities(connection, competition, date):
    history = get_league_history(connection, competition, date)

    if len(history) < 30:
        return None

    total = len(history)

    results = defaultdict(int)

    for home_goals, away_goals in history:
        for market, outcome_function in MARKETS.items():
            results[market] += outcome_function(home_goals, away_goals)

    return {
        market: results[market] / total
        for market in MARKETS
    }


def main():
    connection = sqlite3.connect(DB_PATH)

    matches = get_matches(connection)

    print("=" * 50)
    print("COMPARAISON MODELE VS BASELINE")
    print("=" * 50)
    print(f"Matchs à analyser : {len(matches)}")

    model_results = defaultdict(list)
    baseline_results = defaultdict(list)

    ignored = 0

    for match in matches:
        (
            match_id,
            competition,
            date,
            home_id,
            away_id,
            home_goals,
            away_goals,
        ) = match

        model = calculate_model_probabilities(
            connection, competition, date, home_id, away_id
        )

        baseline = calculate_baseline_probabilities(
            connection, competition, date
        )

        if model is None or baseline is None:
            ignored += 1
            continue

        for market, outcome_function in MARKETS.items():
            outcome = outcome_function(home_goals, away_goals)

            model_results[market].append(
                (model[market], outcome)
            )

            baseline_results[market].append(
                (baseline[market], outcome)
            )

    print("\n" + "=" * 50)
    print("RESULTATS DE LA COMPARAISON")
    print("=" * 50)

    print(f"Matchs évalués : {len(model_results['Over 1.5'])}")
    print(f"Matchs ignorés : {ignored}")

    for market in MARKETS:
        model_data = model_results[market]
        baseline_data = baseline_results[market]

        if not model_data:
            continue

        model_brier = brier_score(model_data)
        baseline_brier = brier_score(baseline_data)

        model_log = log_loss(model_data)
        baseline_log = log_loss(baseline_data)

        print(f"\n--- {market} ---")

        print(
            f"Modèle actuel  | Brier : {model_brier:.4f}"
            f" | Log Loss : {model_log:.4f}"
        )

        print(
            f"Baseline       | Brier : {baseline_brier:.4f}"
            f" | Log Loss : {baseline_log:.4f}"
        )

        difference = baseline_brier - model_brier

        if difference > 0:
            print(
                f"Avantage modèle : {difference:.4f}"
                " (meilleur Brier)"
            )
        elif difference < 0:
            print(
                f"Avantage baseline : {-difference:.4f}"
                " (meilleur Brier)"
            )
        else:
            print("Egalite sur le Brier Score")

    connection.close()

    print("\nComparaison terminée.")


if __name__ == "__main__":
    main()
