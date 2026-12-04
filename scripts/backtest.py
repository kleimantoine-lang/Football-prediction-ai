
import sqlite3
import math
import sys
from pathlib import Path
from collections import defaultdict


# ==========================================
# CONFIGURATION
# ==========================================

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "database" / "football.db"

# Permet d'importer le moteur depuis src/statistics
sys.path.insert(0, str(ROOT))

from src.statistics.prediction_engine import predict_expected_goals


SEASON_START = "2024-07-01"
SEASON_END = "2025-07-01"

MAX_GOALS = 15
EPSILON = 1e-15


MARKETS = {
    "Over 1.5": lambda h, a: int(h + a >= 2),
    "Over 2.5": lambda h, a: int(h + a >= 3),
    "Over 3.5": lambda h, a: int(h + a >= 4),
    "BTTS Oui": lambda h, a: int(h > 0 and a > 0),
}


# ==========================================
# PROBABILITES DE POISSON
# ==========================================

def poisson_probability(expected, goals):
    return (
        math.exp(-expected)
        * expected ** goals
        / math.factorial(goals)
    )


def predict_probabilities(lambda_home, lambda_away):
    """Calcule les probabilités des marchés à partir des buts attendus."""

    home_probs = [
        poisson_probability(lambda_home, goals)
        for goals in range(MAX_GOALS + 1)
    ]

    away_probs = [
        poisson_probability(lambda_away, goals)
        for goals in range(MAX_GOALS + 1)
    ]

    scores = []

    for home in range(MAX_GOALS + 1):
        for away in range(MAX_GOALS + 1):
            probability = (
                home_probs[home] * away_probs[away]
            )

            scores.append((home, away, probability))

    # Normalisation de la distribution
    total = sum(probability for _, _, probability in scores)

    scores = [
        (home, away, probability / total)
        for home, away, probability in scores
    ]

    predictions = {}

    for market, outcome_function in MARKETS.items():
        predictions[market] = sum(
            probability
            for home, away, probability in scores
            if outcome_function(home, away) == 1
        )

    return predictions


# ==========================================
# BASELINE HISTORIQUE
# ==========================================

def calculate_baseline(cursor, competition, date):
    """
    Calcule les fréquences historiques du championnat
    en utilisant uniquement les matchs antérieurs à la date.
    """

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

    for home_goals, away_goals in history:
        for market, outcome_function in MARKETS.items():
            totals[market] += outcome_function(
                home_goals,
                away_goals
            )

    return {
        market: totals[market] / len(history)
        for market in MARKETS
    }


# ==========================================
# METRIQUES
# ==========================================

def calculate_metrics(results):
    """Calcule Brier Score, Log Loss et taux de réussite."""

    if not results:
        return None

    brier_total = 0
    log_loss_total = 0
    correct = 0

    for prediction, actual in results:

        prediction = max(
            EPSILON,
            min(1 - EPSILON, prediction)
        )

        brier_total += (prediction - actual) ** 2

        log_loss_total -= (
            actual * math.log(prediction)
            + (1 - actual) * math.log(1 - prediction)
        )

        predicted_result = prediction >= 0.5

        if predicted_result == bool(actual):
            correct += 1

    total = len(results)

    return {
        "count": total,
        "brier": brier_total / total,
        "log_loss": log_loss_total / total,
        "accuracy": correct / total * 100
    }


# ==========================================
# AFFICHAGE DES RESULTATS
# ==========================================

def display_comparison(model_results, baseline_results):
    print("\n========== COMPARAISON DES MODELES ==========")

    for market in MARKETS:

        model_metrics = calculate_metrics(
            model_results[market]
        )

        baseline_metrics = calculate_metrics(
            baseline_results[market]
        )

        print(f"\n--- {market} ---")

        if model_metrics is None or baseline_metrics is None:
            print("Pas assez de données.")
            continue

        print(
            f"Nouveau moteur | Brier : {model_metrics['brier']:.4f}"
            f" | Log Loss : {model_metrics['log_loss']:.4f}"
        )

        print(
            f"Baseline       | Brier : {baseline_metrics['brier']:.4f}"
            f" | Log Loss : {baseline_metrics['log_loss']:.4f}"
        )

        difference = (
            baseline_metrics["brier"]
            - model_metrics["brier"]
        )

        if difference > 0:
            print(
                f"Avantage nouveau moteur : {difference:.4f}"
            )
        elif difference < 0:
            print(
                f"Avantage baseline : {-difference:.4f}"
            )
        else:
            print("Egalite sur le Brier Score")

        print(
            f"Réussite nouveau moteur : "
            f"{model_metrics['accuracy']:.1f} %"
        )

        print(
            f"Réussite baseline : "
            f"{baseline_metrics['accuracy']:.1f} %"
        )


# ==========================================
# BACKTEST PRINCIPAL
# ==========================================

def run_backtest():

    print("\n========== FOOTBALL AI BACKTEST ==========")

    print(f"Saison testée : {SEASON_START} à {SEASON_END}")
    print("Moteur : forces offensives et défensives")
    print("Pondération : forme récente et domicile/extérieur")

    model_results = defaultdict(list)
    baseline_results = defaultdict(list)

    tested = 0
    skipped = 0

    with sqlite3.connect(DB) as connection:

        cursor = connection.cursor()

        target_matches = cursor.execute(
            """
            SELECT
                m.match_date,
                m.competition,
                m.home_team_id,
                m.away_team_id,
                m.home_goals,
                m.away_goals
            FROM matches m
            WHERE m.match_date >= ?
              AND m.match_date < ?
              AND m.home_goals IS NOT NULL
              AND m.away_goals IS NOT NULL
            ORDER BY m.match_date, m.id
            """,
            (SEASON_START, SEASON_END)
        ).fetchall()

        print(
            f"\nMatchs historiques à tester : "
            f"{len(target_matches)}"
        )

        print("\nCalcul des prédictions en cours...")

        for index, match in enumerate(target_matches, start=1):

            (
                date,
                competition,
                home_id,
                away_id,
                actual_home,
                actual_away
            ) = match

            try:
                # Nouveau moteur avec historique arrêté
                # strictement avant la date du match.
                prediction = predict_expected_goals(
                    cursor,
                    home_id,
                    away_id,
                    competition,
                    as_of_date=date
                )

                # Baseline calculée avec les mêmes limites temporelles.
                baseline = calculate_baseline(
                    cursor,
                    competition,
                    date
                )

                if baseline is None:
                    skipped += 1
                    continue

                model_probabilities = predict_probabilities(
                    prediction["lambda_home"],
                    prediction["lambda_away"]
                )

                for market, outcome_function in MARKETS.items():

                    actual = outcome_function(
                        actual_home,
                        actual_away
                    )

                    model_results[market].append(
                        (model_probabilities[market], actual)
                    )

                    baseline_results[market].append(
                        (baseline[market], actual)
                    )

                tested += 1

            except ValueError:
                # Historique insuffisant ou données invalides.
                skipped += 1

            if index % 200 == 0:
                print(
                    f"Progression : {index}/"
                    f"{len(target_matches)} matchs"
                )

    # ======================================
    # RESULTATS
    # ======================================

    print("\n========== RESULTATS ==========")

    print(f"Matchs testés : {tested}")
    print(f"Matchs ignorés : {skipped}")

    print(
        "\nLes deux méthodes sont évaluées "
        "sur exactement les mêmes matchs."
    )

    display_comparison(
        model_results,
        baseline_results
    )

    print("\n=========================================")
    print("Fin du backtest.")


# ==========================================
# EXECUTION
# ==========================================

if __name__ == "__main__":

    try:
        run_backtest()

    except Exception as error:
        print(f"\nErreur pendant le backtest : {error}")
        raise
