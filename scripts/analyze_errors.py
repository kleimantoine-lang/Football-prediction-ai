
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


# Paramètres du modèle testé
engine.RECENT_MATCHES = 20
engine.VENUE_WEIGHT = 0.60
engine.GENERAL_WEIGHT = 0.40

TOP_N = 10


def create_bucket():
    return {
        market: {
            "model_errors": [],
            "baseline_errors": [],
            "details": [],
        }
        for market in MARKETS
    }


def analyze_errors():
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

    all_results = create_bucket()
    competition_results = defaultdict(create_bucket)

    tested = 0
    skipped = 0

    print("\n==============================================")
    print(" ANALYSE DETAILLEE DES ERREURS")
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

            model_probabilities = calculate_market_probabilities(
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

            cursor.execute(
                """
                SELECT name
                FROM teams
                WHERE id = ?
                """,
                (home_team_id,),
            )
            home_row = cursor.fetchone()

            cursor.execute(
                """
                SELECT name
                FROM teams
                WHERE id = ?
                """,
                (away_team_id,),
            )
            away_row = cursor.fetchone()

            home_name = home_row[0] if home_row else str(home_team_id)
            away_name = away_row[0] if away_row else str(away_team_id)

            score = f"{home_goals}-{away_goals}"

            for market in MARKETS:
                actual = actual_results[market]
                model_probability = model_probabilities[market]
                baseline_probability = baseline_probabilities[market]

                model_error = abs(model_probability - actual)
                baseline_error = abs(baseline_probability - actual)

                detail = {
                    "date": match_date,
                    "competition": competition,
                    "match": f"{home_name} - {away_name}",
                    "score": score,
                    "actual": actual,
                    "model_probability": model_probability,
                    "baseline_probability": baseline_probability,
                    "model_error": model_error,
                    "baseline_error": baseline_error,
                    "signed_error": model_probability - actual,
                }

                all_results[market]["model_errors"].append(model_error)
                all_results[market]["baseline_errors"].append(
                    baseline_error
                )
                all_results[market]["details"].append(detail)

                competition_results[competition][market][
                    "model_errors"
                ].append(model_error)

                competition_results[competition][market][
                    "baseline_errors"
                ].append(baseline_error)

                competition_results[competition][market][
                    "details"
                ].append(detail)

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
    print(" BILAN")
    print("==============================================")
    print(f"Matchs testés : {tested}")
    print(f"Matchs ignorés : {skipped}")

    print_global_analysis(all_results)

    for competition in sorted(competition_results):
        print_competition_analysis(
            competition,
            competition_results[competition],
        )

    print("\n==============================================")
    print(" FIN DE L'ANALYSE")
    print("==============================================")


def print_global_analysis(results):
    print("\n==============================================")
    print(" ERREURS GLOBALES PAR MARCHE")
    print("==============================================")

    for market in MARKETS:
        data = results[market]

        if not data["model_errors"]:
            continue

        model_average = (
            sum(data["model_errors"]) / len(data["model_errors"])
        )

        baseline_average = (
            sum(data["baseline_errors"])
            / len(data["baseline_errors"])
        )

        print(f"\n{market}")
        print(f"Erreur moyenne modèle   : {model_average:.4f}")
        print(f"Erreur moyenne baseline : {baseline_average:.4f}")

        difference = model_average - baseline_average

        if difference > 0:
            print(f"Le modèle fait moins bien de {difference:.4f}")
        else:
            print(f"Le modèle fait mieux de {abs(difference):.4f}")

        details = data["details"]

        # Prédictions les plus éloignées du résultat réel
        worst = sorted(
            details,
            key=lambda item: item["model_error"],
            reverse=True,
        )[:TOP_N]

        print(f"\nTOP {TOP_N} DES ERREURS DU MODÈLE")

        for item in worst:
            print(
                f"{item['date']} | {item['competition']} | "
                f"{item['match']} ({item['score']})"
            )

            print(
                f"  Réel : {item['actual']:.0f} | "
                f"Modèle : {item['model_probability'] * 100:.1f}% | "
                f"Baseline : {item['baseline_probability'] * 100:.1f}%"
            )

            print(
                f"  Erreur modèle : {item['model_error']:.3f} | "
                f"Erreur baseline : {item['baseline_error']:.3f}"
            )


def print_competition_analysis(competition, results):
    print("\n==============================================")
    print(f" CHAMPIONNAT : {competition}")
    print("==============================================")

    for market in MARKETS:
        data = results[market]

        if not data["model_errors"]:
            continue

        model_average = (
            sum(data["model_errors"]) / len(data["model_errors"])
        )

        baseline_average = (
            sum(data["baseline_errors"])
            / len(data["baseline_errors"])
        )

        print(f"\n{market}")
        print(f"Erreur modèle   : {model_average:.4f}")
        print(f"Erreur baseline : {baseline_average:.4f}")

        difference = model_average - baseline_average

        if difference > 0:
            print("Verdict : baseline meilleure")
        elif difference < 0:
            print("Verdict : modèle meilleur")
        else:
            print("Verdict : égalité")


if __name__ == "__main__":
    analyze_errors()
