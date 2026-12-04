
import sys
import sqlite3
import math
from pathlib import Path
from collections import defaultdict

from sklearn.linear_model import LogisticRegression
from sklearn.isotonic import IsotonicRegression

ROOT_DIR = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT_DIR / "scripts"

sys.path.insert(0, str(ROOT_DIR))
sys.path.insert(0, str(SCRIPTS_DIR))

from validate_model import (
    MARKETS,
    START_DATE,
    END_DATE,
    calculate_market_probabilities,
    get_actual_results,
    get_baseline,
)

from src.statistics import prediction_engine as engine


# Paramètres du moteur actuel : aucun changement du moteur
engine.RECENT_MATCHES = 20
engine.VENUE_WEIGHT = 0.60
engine.GENERAL_WEIGHT = 0.40

TRAIN_RATIO = 0.70
MIN_TRAIN_SAMPLES = 100
EPSILON = 1e-8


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


def create_result_bucket():
    return {
        market: {
            "original": [],
            "baseline": [],
            "platt": [],
            "isotonic": [],
        }
        for market in MARKETS
    }


def fit_calibrators(training_rows):
    """
    Entraîne deux calibrateurs sur les seules données passées.
    training_rows contient des couples (probabilité, résultat).
    """
    x = [row[0] for row in training_rows]
    y = [row[1] for row in training_rows]

    if len(x) < MIN_TRAIN_SAMPLES or len(set(y)) < 2:
        return None, None

    platt = LogisticRegression(solver="lbfgs")
    platt.fit([[value] for value in x], y)

    isotonic = IsotonicRegression(
        y_min=0,
        y_max=1,
        out_of_bounds="clip",
    )
    isotonic.fit(x, y)

    return platt, isotonic


def print_results(title, results):
    print(f"\n{title}")
    print("-" * len(title))

    for market in MARKETS:
        print(f"\n{market}")

        methods = [
            ("Original", results[market]["original"]),
            ("Baseline", results[market]["baseline"]),
            ("Platt", results[market]["platt"]),
            ("Isotonic", results[market]["isotonic"]),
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


def run_calibration_test():
    database_path = ROOT_DIR / "data" / "database" / "football.db"

    if not database_path.exists():
        print("Base de données introuvable.")
        return

    connection = sqlite3.connect(database_path)
    cursor = connection.cursor()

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
        (START_DATE, END_DATE),
    )

    matches = cursor.fetchall()

    # Collecte chronologique des prédictions hors fuite de données.
    records_by_competition = defaultdict(list)

    tested = 0
    skipped = 0

    print("\n==============================================")
    print(" CALIBRATION AVANCÉE")
    print(" Platt et Isotonic")
    print(" Saison 2025-2026")
    print("==============================================")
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

            records_by_competition[competition].append(row)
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

    connection.close()

    print("\n==============================================")
    print(" BILAN DE LA COLLECTE")
    print("==============================================")
    print(f"Matchs traités : {tested}")
    print(f"Matchs ignorés : {skipped}")

    global_results = create_result_bucket()
    competition_results = {}

    total_training = 0
    total_testing = 0

    # Séparation chronologique indépendante pour chaque championnat.
    for competition in sorted(records_by_competition):
        records = sorted(
            records_by_competition[competition],
            key=lambda row: row["date"],
        )

        split_index = int(len(records) * TRAIN_RATIO)

        training_records = records[:split_index]
        testing_records = records[split_index:]

        if not training_records or not testing_records:
            print(f"\n{competition} : données insuffisantes.")
            continue

        print(f"\n{competition}")
        print(
            f"Entraînement : {len(training_records)} matchs | "
            f"Test : {len(testing_records)} matchs"
        )

        total_training += len(training_records)
        total_testing += len(testing_records)

        results = create_result_bucket()

        for market in MARKETS:
            training_rows = [
                (
                    row["markets"][market]["original"],
                    row["markets"][market]["actual"],
                )
                for row in training_records
            ]

            platt, isotonic = fit_calibrators(training_rows)

            if platt is None or isotonic is None:
                print(
                    f"  {market} : calibrateurs non entraînés "
                    f"(données insuffisantes)."
                )
                continue

            # Évaluation uniquement sur la période future.
            for row in testing_records:
                values = row["markets"][market]

                actual = values["actual"]
                original = values["original"]
                baseline = values["baseline"]

                platt_probability = platt.predict_proba(
                    [[original]]
                )[0][1]

                isotonic_probability = isotonic.predict(
                    [original]
                )[0]

                results[market]["original"].append(
                    (actual, original)
                )
                results[market]["baseline"].append(
                    (actual, baseline)
                )
                results[market]["platt"].append(
                    (actual, platt_probability)
                )
                results[market]["isotonic"].append(
                    (actual, isotonic_probability)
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
                global_results[market]["isotonic"].append(
                    (actual, isotonic_probability)
                )

        competition_results[competition] = results

    print("\n==============================================")
    print(" RÉSUMÉ DE LA SÉPARATION")
    print("==============================================")
    print(f"Matchs d'entraînement : {total_training}")
    print(f"Matchs de test : {total_testing}")
    print("Les matchs de test sont postérieurs aux matchs d'entraînement.")

    print_results("RÉSULTATS GLOBAUX SUR LA PÉRIODE DE TEST", global_results)

    for competition in sorted(competition_results):
        print_results(
            f"CHAMPIONNAT : {competition}",
            competition_results[competition],
        )

    print("\n==============================================")
    print(" FIN DU TEST")
    print("==============================================")
    print("Brier et Log Loss : plus bas = meilleur.")
    print("Accuracy : plus haut = meilleur.")
    print(
        "Les résultats restent exploratoires : "
        "la saison 2025-2026 a déjà servi aux analyses précédentes."
    )


if __name__ == "__main__":
    run_calibration_test()
