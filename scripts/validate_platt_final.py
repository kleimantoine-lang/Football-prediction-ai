
import sys
import sqlite3
import math
from pathlib import Path
from collections import defaultdict

from sklearn.linear_model import LogisticRegression

ROOT_DIR = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT_DIR / "scripts"

sys.path.insert(0, str(ROOT_DIR))
sys.path.insert(0, str(SCRIPTS_DIR))

from validate_model import (
    calculate_market_probabilities,
    get_actual_results,
    get_baseline,
    MARKETS,
)

from src.statistics import prediction_engine as engine


# ============================================================
# CONFIGURATION
# ============================================================

TRAIN_START = "2016-07-01"
TRAIN_END = "2025-07-01"

TEST_START = "2025-07-01"
TEST_END = "2026-07-01"

RECENT_MATCHES = 20
VENUE_WEIGHT = 0.60
GENERAL_WEIGHT = 0.40

MIN_TRAIN_SAMPLES = 100
EPSILON = 1e-8


engine.RECENT_MATCHES = RECENT_MATCHES
engine.VENUE_WEIGHT = VENUE_WEIGHT
engine.GENERAL_WEIGHT = GENERAL_WEIGHT


# ============================================================
# METRICS
# ============================================================

def calculate_metrics(results):
    if not results:
        return None

    brier = 0
    log_loss = 0
    correct = 0

    for actual, probability in results:
        probability = max(
            EPSILON,
            min(1 - EPSILON, float(probability)),
        )

        brier += (probability - actual) ** 2

        log_loss -= (
            actual * math.log(probability)
            + (1 - actual) * math.log(1 - probability)
        )

        predicted = 1 if probability >= 0.5 else 0
        correct += predicted == actual

    count = len(results)

    return {
        "brier": brier / count,
        "log_loss": log_loss / count,
        "accuracy": correct / count,
        "count": count,
    }


def create_bucket():
    return {
        market: {
            "original": [],
            "baseline": [],
            "platt": [],
        }
        for market in MARKETS
    }


# ============================================================
# DATA COLLECTION
# ============================================================

def collect_predictions(cursor, start_date, end_date, label):
    """
    Collecte les prédictions historiques.
    Chaque prédiction utilise uniquement les matchs antérieurs
    à la date du match évalué.
    """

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
        ORDER BY match_date, id
        """,
        (start_date, end_date),
    )

    matches = cursor.fetchall()
    records = defaultdict(list)

    tested = 0
    skipped = 0

    print(f"\nCollecte : {label}")
    print(f"Matchs disponibles : {len(matches)}")

    for match in matches:
        (
            match_id,
            competition,
            match_date,
            home_team_id,
            away_team_id,
            home_goals,
            away_goals,
        ) = match

        try:
            prediction = engine.predict_expected_goals(
                cursor,
                home_team_id,
                away_team_id,
                competition,
                as_of_date=match_date,
            )

            if not prediction:
                skipped += 1
                continue

            home_xg = prediction["lambda_home"]
            away_xg = prediction["lambda_away"]

            if (
                home_xg < 0
                or away_xg < 0
                or home_xg > 15
                or away_xg > 15
            ):
                skipped += 1
                continue

            probabilities = calculate_market_probabilities(
                home_xg,
                away_xg,
            )

            actuals = get_actual_results(
                home_goals,
                away_goals,
            )

            baseline = get_baseline(
                cursor,
                competition,
                match_date,
            )

            if baseline is None:
                skipped += 1
                continue

            row = {
                "date": match_date,
                "markets": {},
            }

            for market in MARKETS:
                row["markets"][market] = {
                    "actual": actuals[market],
                    "original": probabilities[market],
                    "baseline": baseline[market],
                }

            records[competition].append(row)
            tested += 1

        except ValueError as error:
            skipped += 1

            if "Historique insuffisant" not in str(error):
                print(f"Erreur match {match_id} : {error}")

        except Exception as error:
            skipped += 1
            print(
                f"Erreur match {match_id} : "
                f"{type(error).__name__}: {error}"
            )

    print(f"Matchs traités : {tested}")
    print(f"Matchs ignorés : {skipped}")

    return records


# ============================================================
# TRAINING PLATT
# ============================================================

def train_platt(training_rows):
    """
    Entraîne une régression logistique à partir des
    probabilités historiques et des résultats correspondants.
    """

    if len(training_rows) < MIN_TRAIN_SAMPLES:
        return None

    x = [
        [probability]
        for probability, actual in training_rows
    ]

    y = [
        actual
        for probability, actual in training_rows
    ]

    if len(set(y)) < 2:
        return None

    calibrator = LogisticRegression(solver="lbfgs")
    calibrator.fit(x, y)

    return calibrator


# ============================================================
# DISPLAY
# ============================================================

def print_results(title, results):
    print(f"\n{title}")
    print("-" * len(title))

    for market in MARKETS:
        print(f"\n{market}")

        methods = [
            ("Original", results[market]["original"]),
            ("Baseline", results[market]["baseline"]),
            ("Platt", results[market]["platt"]),
        ]

        for name, values in methods:
            metrics = calculate_metrics(values)

            if metrics is None:
                print(f"{name:<12} : pas de données")
                continue

            print(
                f"{name:<12} | "
                f"Brier {metrics['brier']:.4f} | "
                f"Log Loss {metrics['log_loss']:.4f} | "
                f"Accuracy {metrics['accuracy'] * 100:.1f}% | "
                f"N={metrics['count']}"
            )


# ============================================================
# MAIN VALIDATION
# ============================================================

def validate_platt():
    database_path = ROOT_DIR / "data" / "database" / "football.db"

    if not database_path.exists():
        print("Base de données introuvable.")
        return

    connection = sqlite3.connect(database_path)
    cursor = connection.cursor()

    print("\n==============================================")
    print(" VALIDATION FINALE DE PLATT")
    print("==============================================")
    print(f"Entraînement : {TRAIN_START} -> {TRAIN_END}")
    print(f"Test        : {TEST_START} -> {TEST_END}")
    print(f"Historique  : {RECENT_MATCHES} matchs")
    print(f"Pondération : {VENUE_WEIGHT:.0%}/{GENERAL_WEIGHT:.0%}")

    # 1. Collecte historique pour entraîner les calibrateurs.
    training_data = collect_predictions(
        cursor,
        TRAIN_START,
        TRAIN_END,
        "ENTRAÎNEMENT",
    )

    # 2. Collecte indépendante de la saison de test.
    testing_data = collect_predictions(
        cursor,
        TEST_START,
        TEST_END,
        "TEST FINAL",
    )

    connection.close()

    global_results = create_bucket()
    competition_results = {}

    total_training_samples = 0
    total_test_samples = 0

    # 3. Entraînement par championnat et par marché.
    for competition in sorted(testing_data):
        print(f"\nPréparation : {competition}")

        training_records = training_data.get(competition, [])
        testing_records = testing_data[competition]

        print(f"Matchs d'entraînement disponibles : {len(training_records)}")
        print(f"Matchs de test disponibles : {len(testing_records)}")

        results = create_bucket()

        for market in MARKETS:
            training_rows = [
                (
                    row["markets"][market]["original"],
                    row["markets"][market]["actual"],
                )
                for row in training_records
            ]

            calibrator = train_platt(training_rows)

            if calibrator is None:
                print(
                    f"  {market} : entraînement impossible "
                    f"(moins de {MIN_TRAIN_SAMPLES} exemples "
                    f"ou une seule classe de résultats)."
                )
                continue

            total_training_samples += len(training_rows)

            for row in testing_records:
                values = row["markets"][market]

                actual = values["actual"]
                original = values["original"]
                baseline = values["baseline"]

                platt_probability = calibrator.predict_proba(
                    [[original]]
                )[0][1]

                results[market]["original"].append(
                    (actual, original)
                )

                results[market]["baseline"].append(
                    (actual, baseline)
                )

                results[market]["platt"].append(
                    (actual, platt_probability)
                )

                global_results[market]["original"].append(
                    (actual, original)
                )

                global_results[market]["baseline"].append(
                    (actual, baseline)
                )

                global_results[market]["platt"].append(
                    (actual, platt_probability)
                )

            total_test_samples = max(
                total_test_samples,
                len(results[market]["original"]),
            )

        competition_results[competition] = results

    # 4. Résultats.
    print("\n==============================================")
    print(" RÉSUMÉ FINAL")
    print("==============================================")
    print(
        "Les calibrateurs ont été entraînés uniquement "
        "sur les matchs antérieurs à juillet 2025."
    )
    print(
        "Les résultats 2025-2026 n'ont pas servi "
        "à entraîner Platt."
    )

    print_results(
        "RÉSULTATS GLOBAUX SUR 2025-2026",
        global_results,
    )

    for competition in sorted(competition_results):
        print_results(
            f"CHAMPIONNAT : {competition}",
            competition_results[competition],
        )

    print("\n==============================================")
    print(" FIN DE LA VALIDATION")
    print("==============================================")
    print("Brier et Log Loss : plus bas = meilleur.")
    print("Accuracy : plus haut = meilleur.")
    print(
        "Une amélioration sur cette saison ne garantit "
        "pas les mêmes performances à l'avenir."
    )


if __name__ == "__main__":
    validate_platt()
