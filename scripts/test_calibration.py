
import sys
import sqlite3
from pathlib import Path
from collections import defaultdict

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


# Paramètres du modèle actuel
engine.RECENT_MATCHES = 20
engine.VENUE_WEIGHT = 0.60
engine.GENERAL_WEIGHT = 0.40

# Facteurs de régularisation à tester
CALIBRATION_FACTORS = [0.75, 0.85, 0.90]


def calibrate_probability(probability, factor):
    """
    Rapproche une probabilité de 50 %.
    factor = 1.0 : aucune correction.
    factor = 0.85 : correction modérée.
    """
    return 0.5 + (probability - 0.5) * factor


def calculate_metrics(results):
    if not results:
        return None

    epsilon = 1e-10
    brier = 0
    log_loss = 0
    accuracy = 0

    for actual, probability in results:
        probability = max(
            epsilon,
            min(1 - epsilon, probability),
        )

        brier += (probability - actual) ** 2

        log_loss -= (
            actual * __import__("math").log(probability)
            + (1 - actual) * __import__("math").log(1 - probability)
        )

        prediction = 1 if probability >= 0.5 else 0
        accuracy += prediction == actual

    count = len(results)

    return {
        "brier": brier / count,
        "log_loss": log_loss / count,
        "accuracy": accuracy / count,
    }


def create_result_bucket():
    return {
        market: {
            "original": [],
            "baseline": [],
            "calibrated": {
                factor: [] for factor in CALIBRATION_FACTORS
            },
        }
        for market in MARKETS
    }


def print_metrics(title, results):
    print(f"\n{title}")
    print("-" * len(title))

    for market in MARKETS:
        data = results[market]

        print(f"\n{market}")

        methods = [
            ("Modèle original", data["original"]),
            ("Baseline", data["baseline"]),
        ]

        for factor in CALIBRATION_FACTORS:
            methods.append(
                (
                    f"Correction {factor:.0%}",
                    data["calibrated"][factor],
                )
            )

        for method_name, values in methods:
            metrics = calculate_metrics(values)

            if metrics is None:
                continue

            print(
                f"{method_name:<18} "
                f"| Brier {metrics['brier']:.4f} "
                f"| Log Loss {metrics['log_loss']:.4f} "
                f"| Accuracy {metrics['accuracy'] * 100:.1f}%"
            )


def test_calibration():
    database_path = ROOT_DIR / "data" / "database" / "football.db"

    if not database_path.exists():
        print("Base de données introuvable.")
        return

    connection = sqlite3.connect(database_path)
    cursor = connection.cursor()

    cursor.execute(
        """
        SELECT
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

    results = create_result_bucket()
    competition_results = defaultdict(create_result_bucket)

    tested = 0
    skipped = 0

    print("\n==============================================")
    print(" TEST DE CALIBRATION")
    print(" Saison 2025-2026")
    print("==============================================")
    print(f"Matchs disponibles : {len(matches)}")

    for match in matches:
        (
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

            original_probabilities = calculate_market_probabilities(
                home_xg,
                away_xg,
            )

            actual_results = get_actual_results(
                home_goals,
                away_goals,
            )

            baseline_probabilities = get_baseline(
                cursor,
                competition,
                match_date,
            )

            if baseline_probabilities is None:
                skipped += 1
                continue

            for market in MARKETS:
                actual = actual_results[market]
                original = original_probabilities[market]
                baseline = baseline_probabilities[market]

                results[market]["original"].append(
                    (actual, original)
                )

                results[market]["baseline"].append(
                    (actual, baseline)
                )

                competition_results[competition][market][
                    "original"
                ].append((actual, original))

                competition_results[competition][market][
                    "baseline"
                ].append((actual, baseline))

                for factor in CALIBRATION_FACTORS:
                    corrected = calibrate_probability(
                        original,
                        factor,
                    )

                    results[market]["calibrated"][factor].append(
                        (actual, corrected)
                    )

                    competition_results[competition][market][
                        "calibrated"
                    ][factor].append((actual, corrected))

            tested += 1

        except ValueError as error:
            skipped += 1

            if "Historique insuffisant" not in str(error):
                print(f"Erreur : {error}")

        except Exception as error:
            skipped += 1
            print(f"Erreur : {type(error).__name__}: {error}")

    connection.close()

    print("\n==============================================")
    print(" BILAN")
    print("==============================================")
    print(f"Matchs testés : {tested}")
    print(f"Matchs ignorés : {skipped}")

    print_metrics("RÉSULTATS GLOBAUX", results)

    for competition in sorted(competition_results):
        print_metrics(
            f"CHAMPIONNAT : {competition}",
            competition_results[competition],
        )

    print("\n==============================================")
    print(" FIN DU TEST")
    print("==============================================")
    print("Brier et Log Loss : plus bas = meilleur.")
    print("Accuracy : plus haut = meilleur.")
    print(
        "Cette correction est expérimentale. "
        "Elle ne constitue pas encore une calibration statistique validée."
    )


if __name__ == "__main__":
    test_calibration()
