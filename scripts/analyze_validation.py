import sys
import sqlite3
from pathlib import Path
from collections import defaultdict

# Chemins du projet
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
    calculate_metrics,
)

from src.statistics import prediction_engine as engine


# Paramètres du modèle validé
engine.RECENT_MATCHES = 20
engine.VENUE_WEIGHT = 0.60
engine.GENERAL_WEIGHT = 0.40


def print_metrics(title, results):
    print(f"\n{title}")
    print("-" * len(title))

    for market in MARKETS:
        model = calculate_metrics(results["model"][market])
        baseline = calculate_metrics(results["baseline"][market])

        print(f"\n  {market}")

        if model is None or baseline is None:
            print("  Pas assez de données.")
            continue

        print(
            f"  MODÈLE   | Brier {model['brier']:.4f} "
            f"| Log Loss {model['log_loss']:.4f} "
            f"| Accuracy {model['accuracy'] * 100:.1f}%"
        )

        print(
            f"  BASELINE | Brier {baseline['brier']:.4f} "
            f"| Log Loss {baseline['log_loss']:.4f} "
            f"| Accuracy {baseline['accuracy'] * 100:.1f}%"
        )

        print(
            f"  Écart modèle - baseline : "
            f"Brier {model['brier'] - baseline['brier']:+.4f} "
            f"| Log Loss {model['log_loss'] - baseline['log_loss']:+.4f}"
        )


def new_result_bucket():
    return {
        "model": {market: [] for market in MARKETS},
        "baseline": {market: [] for market in MARKETS},
    }


def analyze_validation():
    database_path = ROOT_DIR / "data" / "database" / "football.db"

    if not database_path.exists():
        print(f"Base de données introuvable : {database_path}")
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

    all_results = new_result_bucket()
    competition_results = defaultdict(new_result_bucket)

    tested_by_competition = defaultdict(int)
    skipped_by_competition = defaultdict(int)

    total_tested = 0
    total_skipped = 0

    print("\n==============================================")
    print(" ANALYSE DE VALIDATION PAR CHAMPIONNAT")
    print(" Saison 2025-2026 | 20 matchs | pondération 60/40")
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
                skipped_by_competition[competition] += 1
                total_skipped += 1
                continue

            home_xg = prediction["lambda_home"]
            away_xg = prediction["lambda_away"]

            if (
                home_xg < 0
                or away_xg < 0
                or home_xg > 15
                or away_xg > 15
            ):
                skipped_by_competition[competition] += 1
                total_skipped += 1
                continue

            probabilities = calculate_market_probabilities(
                home_xg,
                away_xg,
            )

            actual = get_actual_results(
                home_goals,
                away_goals,
            )

            baseline = get_baseline(
                cursor,
                competition,
                match_date,
            )

            if baseline is None:
                skipped_by_competition[competition] += 1
                total_skipped += 1
                continue

            for market in MARKETS:
                pair_model = (
                    actual[market],
                    probabilities[market],
                )

                pair_baseline = (
                    actual[market],
                    baseline[market],
                )

                all_results["model"][market].append(pair_model)
                all_results["baseline"][market].append(pair_baseline)

                competition_results[competition]["model"][market].append(
                    pair_model
                )

                competition_results[competition]["baseline"][market].append(
                    pair_baseline
                )

            tested_by_competition[competition] += 1
            total_tested += 1

        except ValueError as error:
            skipped_by_competition[competition] += 1
            total_skipped += 1

            if "Historique insuffisant" not in str(error):
                print(
                    f"\nErreur match {match_id} "
                    f"({competition}, {match_date}) : {error}"
                )

        except Exception as error:
            skipped_by_competition[competition] += 1
            total_skipped += 1

            print(
                f"\nErreur match {match_id} "
                f"({competition}, {match_date}) : "
                f"{type(error).__name__}: {error}"
            )

    connection.close()

    print("\n==============================================")
    print(" BILAN DES MATCHS")
    print("==============================================")

    print(f"Matchs testés : {total_tested}")
    print(f"Matchs ignorés : {total_skipped}")

    competitions = sorted(
        set(tested_by_competition) | set(skipped_by_competition)
    )

    for competition in competitions:
        print(
            f"{competition:<18} : "
            f"{tested_by_competition[competition]} testés, "
            f"{skipped_by_competition[competition]} ignorés"
        )

    print_metrics("RÉSULTATS GLOBAUX", all_results)

    for competition in sorted(competition_results):
        title = (
            f"CHAMPIONNAT : {competition} "
            f"({tested_by_competition[competition]} matchs testés)"
        )

        print_metrics(
            title,
            competition_results[competition],
        )

    print("\n==============================================")
    print(" FIN DE L'ANALYSE")
    print("==============================================")

    print(
        "Brier et Log Loss : plus bas = meilleur. "
        "Accuracy : plus haut = meilleur."
    )

    print(
        "Cette analyse mesure la qualité statistique des probabilités, "
        "pas la rentabilité de paris."
    )


if __name__ == "__main__":
    analyze_validation()