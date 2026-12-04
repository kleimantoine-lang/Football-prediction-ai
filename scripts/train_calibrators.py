
"""
Entraînement des calibrateurs Platt.

Les prédictions historiques sont recalculées à la date de chaque match.
Les résultats futurs ne sont donc pas utilisés pour prédire ce match.

Période d'entraînement : 2016-07-01 à 2025-07-01.
"""

import sqlite3
import math
from pathlib import Path
from collections import defaultdict
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))
from src.statistics import prediction_engine as engine
from src.statistics.calibration import (
    PlattCalibrator,
    CalibrationRegistry
)


# --------------------------------------------------
# CONFIGURATION
# --------------------------------------------------

ROOT_DIR = Path(__file__).resolve().parent.parent

DB_PATH = ROOT_DIR / "data" / "database" / "football.db"
MODEL_DIR = ROOT_DIR / "models" / "calibrators"

TRAIN_START = "2016-07-01"
TRAIN_END = "2025-07-01"

RECENT_MATCHES = 20
VENUE_WEIGHT = 0.60
GENERAL_WEIGHT = 0.40

MIN_SAMPLES = 100
MAX_GOALS = 15

MARKETS = [
    "over_1.5",
    "over_2.5",
    "over_3.5",
    "btts"
]


# --------------------------------------------------
# PROBABILITÉS DE POISSON
# --------------------------------------------------

def poisson_distribution(lam, max_goals=MAX_GOALS):
    """Construit une distribution de Poisson normalisée."""

    if lam < 0:
        raise ValueError("Lambda ne peut pas être négatif.")

    probabilities = []

    for goals in range(max_goals + 1):
        probability = (
            math.exp(-lam)
            * (lam ** goals)
            / math.factorial(goals)
        )
        probabilities.append(probability)

    total = sum(probabilities)

    if total <= 0:
        raise ValueError("Distribution de Poisson invalide.")

    return [p / total for p in probabilities]


def calculate_market_probabilities(lambda_home, lambda_away):
    """Calcule les probabilités des quatre marchés."""

    home = poisson_distribution(lambda_home)
    away = poisson_distribution(lambda_away)

    total_goals = [0.0] * (MAX_GOALS * 2 + 1)

    for home_goals, p_home in enumerate(home):
        for away_goals, p_away in enumerate(away):
            total_goals[home_goals + away_goals] += (
                p_home * p_away
            )

    def over_probability(line):
        under_or_equal = sum(total_goals[:line + 1])
        return 1.0 - under_or_equal

    btts = (
        (1.0 - home[0])
        * (1.0 - away[0])
    )

    return {
        "over_1.5": over_probability(1),
        "over_2.5": over_probability(2),
        "over_3.5": over_probability(3),
        "btts": btts
    }


# --------------------------------------------------
# RÉSULTATS RÉELS
# --------------------------------------------------

def calculate_real_outcomes(home_goals, away_goals):

    total_goals = home_goals + away_goals

    return {
        "over_1.5": int(total_goals >= 2),
        "over_2.5": int(total_goals >= 3),
        "over_3.5": int(total_goals >= 4),
        "btts": int(home_goals >= 1 and away_goals >= 1)
    }


# --------------------------------------------------
# CHARGEMENT DES MATCHS
# --------------------------------------------------

def load_matches(cursor):

    cursor.execute(
        """
        SELECT
            id,
            competition,
            match_date,
            home_team_id,
            away_team_id,
            home_goals,
            away_goals
        FROM matches
        WHERE match_date >= ?
          AND match_date < ?
          AND home_goals IS NOT NULL
          AND away_goals IS NOT NULL
        ORDER BY match_date ASC, id ASC
        """,
        (TRAIN_START, TRAIN_END)
    )

    return cursor.fetchall()


# --------------------------------------------------
# CONSTRUCTION DES DONNÉES
# --------------------------------------------------

def build_training_data(cursor, matches):

    data = defaultdict(
        lambda: {
            "probabilities": [],
            "outcomes": []
        }
    )

    processed = 0
    skipped = 0

    for index, match in enumerate(matches, start=1):

        (
            match_id,
            competition,
            match_date,
            home_team_id,
            away_team_id,
            home_goals,
            away_goals
        ) = match

        try:
            prediction = engine.predict_expected_goals(
                cursor,
                home_team_id,
                away_team_id,
                competition,
                as_of_date=match_date
            )

            probabilities = calculate_market_probabilities(
                prediction["lambda_home"],
                prediction["lambda_away"]
            )

            outcomes = calculate_real_outcomes(
                home_goals,
                away_goals
            )

            for market in MARKETS:
                key = (competition, market)

                data[key]["probabilities"].append(
                    probabilities[market]
                )

                data[key]["outcomes"].append(
                    outcomes[market]
                )

            processed += 1

        except (ValueError, KeyError, TypeError, ZeroDivisionError):
            skipped += 1

        if index % 500 == 0:
            print(
                f"Progression : {index}/{len(matches)} "
                f"| Traités : {processed} "
                f"| Ignorés : {skipped}"
            )

    return data, processed, skipped


# --------------------------------------------------
# ENTRAÎNEMENT ET SAUVEGARDE
# --------------------------------------------------

def train_calibrators(data):

    registry = CalibrationRegistry()

    print("\nENTRAÎNEMENT DES CALIBRATEURS")
    print("=" * 55)

    for (competition, market), values in sorted(data.items()):

        probabilities = values["probabilities"]
        outcomes = values["outcomes"]

        sample_count = len(probabilities)

        if sample_count < MIN_SAMPLES:
            print(
                f"[IGNORÉ] {competition} - {market} : "
                f"{sample_count} données seulement."
            )
            continue

        try:
            calibrator = PlattCalibrator(
                min_samples=MIN_SAMPLES
            )

            calibrator.fit(
                probabilities,
                outcomes
            )

            registry.add(
                competition,
                market,
                calibrator
            )

            print(
                f"[OK] {competition} - {market} : "
                f"{sample_count} données"
            )

        except ValueError as error:
            print(
                f"[IGNORÉ] {competition} - {market} : {error}"
            )

    if registry.calibrators:
        registry.save(MODEL_DIR)
    else:
        print("\nAucun calibrateur n'a pu être entraîné.")

    return registry


# --------------------------------------------------
# PROGRAMME PRINCIPAL
# --------------------------------------------------

def main():

    print("=" * 55)
    print("ENTRAÎNEMENT DES CALIBRATEURS PLATT")
    print("=" * 55)

    if not DB_PATH.exists():
        raise FileNotFoundError(
            f"Base de données introuvable : {DB_PATH}"
        )

    # Paramètres identiques à la validation précédente.
    engine.RECENT_MATCHES = RECENT_MATCHES
    engine.VENUE_WEIGHT = VENUE_WEIGHT
    engine.GENERAL_WEIGHT = GENERAL_WEIGHT

    connection = sqlite3.connect(DB_PATH)

    try:
        cursor = connection.cursor()

        matches = load_matches(cursor)

        print(f"\nMatchs historiques disponibles : {len(matches)}")
        print(f"Période : {TRAIN_START} au {TRAIN_END}")
        print(f"Historique utilisé : {RECENT_MATCHES} matchs")
        print(f"Pondération domicile/extérieur : {VENUE_WEIGHT:.0%}")

        if not matches:
            print("Aucun match trouvé.")
            return

        data, processed, skipped = build_training_data(
            cursor,
            matches
        )

        print("\nBILAN DES DONNÉES")
        print("=" * 55)
        print(f"Matchs traités : {processed}")
        print(f"Matchs ignorés : {skipped}")

        registry = train_calibrators(data)

        print("\nRÉSULTAT FINAL")
        print("=" * 55)
        print(
            f"Calibrateurs enregistrés : "
            f"{len(registry.calibrators)}"
        )

        print(f"Dossier : {MODEL_DIR}")

    finally:
        connection.close()


if __name__ == "__main__":
    main()
