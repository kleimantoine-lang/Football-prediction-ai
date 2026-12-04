
import sqlite3
import math
import sys
from pathlib import Path
from collections import defaultdict

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "database" / "football.db"

sys.path.insert(0, str(ROOT))

from src.statistics import prediction_engine as engine


# ==========================================
# PERIODES DE TEST
# ==========================================

SEASON_START = "2024-07-01"
SEASON_END = "2025-07-01"

MAX_GOALS = 15
EPSILON = 1e-15

HISTORY_OPTIONS = [5, 10, 15, 20]
VENUE_WEIGHTS = [0.30, 0.50, 0.60]

MARKETS = {
    "Over 1.5": lambda h, a: int(h + a >= 2),
    "Over 2.5": lambda h, a: int(h + a >= 3),
    "Over 3.5": lambda h, a: int(h + a >= 4),
    "BTTS Oui": lambda h, a: int(h > 0 and a > 0),
}


# ==========================================
# POISSON
# ==========================================

def poisson_probability(expected, goals):
    return (
        math.exp(-expected)
        * expected ** goals
        / math.factorial(goals)
    )


def predict_probabilities(lambda_home, lambda_away):

    home_probs = [
        poisson_probability(lambda_home, g)
        for g in range(MAX_GOALS + 1)
    ]

    away_probs = [
        poisson_probability(lambda_away, g)
        for g in range(MAX_GOALS + 1)
    ]

    scores = [
        (h, a, home_probs[h] * away_probs[a])
        for h in range(MAX_GOALS + 1)
        for a in range(MAX_GOALS + 1)
    ]

    total = sum(p for _, _, p in scores)

    scores = [
        (h, a, p / total)
        for h, a, p in scores
    ]

    return {
        market: sum(
            p for h, a, p in scores
            if outcome(h, a) == 1
        )
        for market, outcome in MARKETS.items()
    }


# ==========================================
# BASELINE
# ==========================================

def calculate_baseline(cursor, competition, date):

    history = cursor.execute(
        """
        SELECT home_goals, away_goals
        FROM matches
        WHERE competition = ?
          AND match_date < ?
          AND home_goals IS NOT NULL
          AND away_goals IS NOT NULL
        """,
        (competition, date)
    ).fetchall()

    if len(history) < 30:
        return None

    totals = defaultdict(int)

    for h, a in history:
        for market, outcome in MARKETS.items():
            totals[market] += outcome(h, a)

    return {
        market: totals[market] / len(history)
        for market in MARKETS
    }


# ==========================================
# PREPARATION DES DONNEES
# ==========================================

def prepare_dataset():

    dataset = []

    with sqlite3.connect(DB) as connection:

        cursor = connection.cursor()

        matches = cursor.execute(
            """
            SELECT
                match_date,
                competition,
                home_team_id,
                away_team_id,
                home_goals,
                away_goals
            FROM matches
            WHERE match_date >= ?
              AND match_date < ?
              AND home_goals IS NOT NULL
              AND away_goals IS NOT NULL
            ORDER BY match_date, id
            """,
            (SEASON_START, SEASON_END)
        ).fetchall()

        print(f"Matchs à préparer : {len(matches)}")

        # Sauvegarde des paramètres initiaux
        original = {
            "recent": engine.RECENT_MATCHES,
            "decay": engine.RECENCY_DECAY,
            "venue": engine.VENUE_WEIGHT,
            "general": engine.GENERAL_WEIGHT,
        }

        # On prépare les données pour chaque taille d'historique.
        for history_size in HISTORY_OPTIONS:

            engine.RECENT_MATCHES = history_size

            for match in matches:

                date, competition, home_id, away_id, hg, ag = match

                baseline = calculate_baseline(
                    cursor, competition, date
                )

                if baseline is None:
                    continue

                try:
                    prediction = engine.predict_expected_goals(
                        cursor,
                        home_id,
                        away_id,
                        competition,
                        as_of_date=date
                    )

                    dataset.append({
                        "history": history_size,
                        "competition": competition,
                        "date": date,
                        "home_id": home_id,
                        "away_id": away_id,
                        "home_goals": hg,
                        "away_goals": ag,
                        "baseline": baseline,
                    })

                except ValueError:
                    continue

            print(
                f"Historique {history_size} matchs préparé."
            )

        # Restauration des paramètres
        engine.RECENT_MATCHES = original["recent"]
        engine.RECENCY_DECAY = original["decay"]
        engine.VENUE_WEIGHT = original["venue"]
        engine.GENERAL_WEIGHT = original["general"]

    return dataset


# ==========================================
# EVALUATION D'UNE CONFIGURATION
# ==========================================

def calculate_brier(results):

    if not results:
        return None

    return sum(
        (p - actual) ** 2
        for p, actual in results
    ) / len(results)


def evaluate_configuration(dataset, history_size, venue_weight):

    general_weight = 1 - venue_weight

    results = defaultdict(list)

    original = {
        "recent": engine.RECENT_MATCHES,
        "decay": engine.RECENCY_DECAY,
        "venue": engine.VENUE_WEIGHT,
        "general": engine.GENERAL_WEIGHT,
    }

    engine.RECENT_MATCHES = history_size
    engine.VENUE_WEIGHT = venue_weight
    engine.GENERAL_WEIGHT = general_weight

    try:
        with sqlite3.connect(DB) as connection:

            cursor = connection.cursor()

            selected = [
                row for row in dataset
                if row["history"] == history_size
            ]

            for row in selected:

                try:
                    prediction = engine.predict_expected_goals(
                        cursor,
                        row["home_id"],
                        row["away_id"],
                        row["competition"],
                        as_of_date=row["date"]
                    )

                    probabilities = predict_probabilities(
                        prediction["lambda_home"],
                        prediction["lambda_away"]
                    )

                    for market, outcome in MARKETS.items():

                        actual = outcome(
                            row["home_goals"],
                            row["away_goals"]
                        )

                        results[market].append(
                            (probabilities[market], actual)
                        )

                except ValueError:
                    continue

    finally:
        engine.RECENT_MATCHES = original["recent"]
        engine.RECENCY_DECAY = original["decay"]
        engine.VENUE_WEIGHT = original["venue"]
        engine.GENERAL_WEIGHT = original["general"]

    scores = {
        market: calculate_brier(values)
        for market, values in results.items()
    }

    return scores, len(results["Over 1.5"])


# ==========================================
# OPTIMISATION
# ==========================================

def main():

    print("\n========== OPTIMISATION DU MOTEUR ==========")

    print("Préparation des données...")
    dataset = prepare_dataset()

    print(f"\nLignes préparées : {len(dataset)}")

    all_results = []

    total_configs = (
        len(HISTORY_OPTIONS) * len(VENUE_WEIGHTS)
    )

    config_number = 0

    for history_size in HISTORY_OPTIONS:

        for venue_weight in VENUE_WEIGHTS:

            config_number += 1

            print(
                f"\nConfiguration {config_number}/{total_configs}"
            )

            print(
                f"Historique : {history_size} matchs | "
                f"Domicile/extérieur : {venue_weight:.0%} | "
                f"Général : {1 - venue_weight:.0%}"
            )

            scores, tested = evaluate_configuration(
                dataset,
                history_size,
                venue_weight
            )

            if tested == 0:
                print("Aucun match évaluable.")
                continue

            average_score = sum(
                value for value in scores.values()
                if value is not None
            ) / len([
                value for value in scores.values()
                if value is not None
            ])

            all_results.append({
                "history": history_size,
                "venue_weight": venue_weight,
                "tested": tested,
                "scores": scores,
                "average": average_score,
            })

            print(f"Matchs évalués : {tested}")

            for market, score in scores.items():
                if score is not None:
                    print(f"{market} : {score:.4f}")

            print(f"Moyenne des Brier Scores : {average_score:.4f}")

    # ======================================
    # CLASSEMENT
    # ======================================

    print("\n========== CLASSEMENT FINAL ==========")

    all_results.sort(key=lambda x: x["average"])

    for rank, result in enumerate(all_results, start=1):

        print(
            f"{rank}. Historique {result['history']} | "
            f"Domicile/extérieur {result['venue_weight']:.0%} | "
            f"Brier moyen {result['average']:.4f} | "
            f"{result['tested']} matchs"
        )

    if all_results:
        best = all_results[0]

        print("\nMEILLEURE CONFIGURATION")
        print(f"Historique : {best['history']} matchs")
        print(
            f"Domicile/extérieur : "
            f"{best['venue_weight']:.0%}"
        )
        print(
            f"Forme générale : "
            f"{1 - best['venue_weight']:.0%}"
        )
        print(f"Brier moyen : {best['average']:.4f}")

    print("\n======================================")
    print("Optimisation terminée.")


if __name__ == "__main__":
    main()
