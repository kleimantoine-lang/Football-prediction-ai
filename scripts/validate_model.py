
import sys
import sqlite3
import math
from pathlib import Path
from datetime import date

# Permet d'importer le moteur depuis la racine du projet
ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from src.statistics import prediction_engine as engine


# ==========================================
# PARAMÈTRES FIXÉS AVANT LA VALIDATION
# ==========================================

engine.RECENT_MATCHES = 20
engine.VENUE_WEIGHT = 0.60
engine.GENERAL_WEIGHT = 0.40

START_DATE = "2025-07-01"
END_DATE = "2026-07-01"

MAX_GOALS = 15
MARKETS = ["Over 1.5", "Over 2.5", "Over 3.5", "BTTS"]


# ==========================================
# CALCUL DES PROBABILITÉS DE POISSON
# ==========================================

def poisson_probabilities(expected_goals):
    probabilities = []

    for goals in range(MAX_GOALS + 1):
        probability = (
            math.exp(-expected_goals)
            * expected_goals ** goals
            / math.factorial(goals)
        )
        probabilities.append(probability)

    total = sum(probabilities)

    if total <= 0:
        raise ValueError("Distribution de Poisson invalide.")

    return [p / total for p in probabilities]


def calculate_market_probabilities(home_xg, away_xg):
    home_probs = poisson_probabilities(home_xg)
    away_probs = poisson_probabilities(away_xg)

    over_15 = 0
    over_25 = 0
    over_35 = 0
    btts = 0

    for home_goals, home_probability in enumerate(home_probs):
        for away_goals, away_probability in enumerate(away_probs):
            probability = home_probability * away_probability
            total_goals = home_goals + away_goals

            if total_goals >= 2:
                over_15 += probability

            if total_goals >= 3:
                over_25 += probability

            if total_goals >= 4:
                over_35 += probability

            if home_goals >= 1 and away_goals >= 1:
                btts += probability

    return {
        "Over 1.5": over_15,
        "Over 2.5": over_25,
        "Over 3.5": over_35,
        "BTTS": btts,
    }


# ==========================================
# RÉSULTATS RÉELS
# ==========================================

def get_actual_results(home_goals, away_goals):
    return {
        "Over 1.5": int(home_goals + away_goals >= 2),
        "Over 2.5": int(home_goals + away_goals >= 3),
        "Over 3.5": int(home_goals + away_goals >= 4),
        "BTTS": int(home_goals >= 1 and away_goals >= 1),
    }


# ==========================================
# BASELINE HISTORIQUE
# ==========================================

def get_baseline(cursor, competition, match_date):
    cursor.execute("""
        SELECT
            COUNT(*) AS total,
            SUM(CASE WHEN home_goals + away_goals >= 2
                THEN 1 ELSE 0 END) AS over_15,
            SUM(CASE WHEN home_goals + away_goals >= 3
                THEN 1 ELSE 0 END) AS over_25,
            SUM(CASE WHEN home_goals + away_goals >= 4
                THEN 1 ELSE 0 END) AS over_35,
            SUM(CASE WHEN home_goals >= 1 AND away_goals >= 1
                THEN 1 ELSE 0 END) AS btts
        FROM matches
        WHERE competition = ?
          AND match_date < ?
          AND home_goals IS NOT NULL
          AND away_goals IS NOT NULL
    """, (competition, match_date))

    row = cursor.fetchone()

    total = row[0] or 0

    if total == 0:
        return None

    return {
        "Over 1.5": (row[1] or 0) / total,
        "Over 2.5": (row[2] or 0) / total,
        "Over 3.5": (row[3] or 0) / total,
        "BTTS": (row[4] or 0) / total,
    }


# ==========================================
# MÉTRIQUES
# ==========================================

def calculate_metrics(results):
    if not results:
        return None

    actual = [item[0] for item in results]
    predicted = [item[1] for item in results]

    brier = sum(
        (prediction - outcome) ** 2
        for outcome, prediction in zip(actual, predicted)
    ) / len(results)

    epsilon = 1e-15
    log_loss = -sum(
        outcome * math.log(max(epsilon, min(1 - epsilon, prediction)))
        + (1 - outcome) * math.log(
            max(epsilon, min(1 - epsilon, 1 - prediction))
        )
        for outcome, prediction in zip(actual, predicted)
    ) / len(results)

    accuracy = sum(
        int((prediction >= 0.5) == bool(outcome))
        for outcome, prediction in zip(actual, predicted)
    ) / len(results)

    return {
        "brier": brier,
        "log_loss": log_loss,
        "accuracy": accuracy,
        "count": len(results),
    }


# ==========================================
# VALIDATION PRINCIPALE
# ==========================================

def validate_model():
    database_path = ROOT_DIR / "data" / "database" / "football.db"

    if not database_path.exists():
        print(f"Base de données introuvable : {database_path}")
        return

    connection = sqlite3.connect(database_path)
    cursor = connection.cursor()

    cursor.execute("""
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
    """, (START_DATE, END_DATE))

    matches = cursor.fetchall()

    print("\n==========================================")
    print(" VALIDATION DU MODÈLE - SAISON 2025-2026")
    print("==========================================")
    print(f"Matchs disponibles : {len(matches)}")
    print("Paramètres : 20 matchs, 60 % domicile/extérieur")
    print("             40 % forme générale")
    print("------------------------------------------")

    model_results = {market: [] for market in MARKETS}
    baseline_results = {market: [] for market in MARKETS}

    tested = 0
    skipped = 0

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
            # Le moteur ne doit utiliser que les matchs antérieurs
            # à la date du match testé.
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

            actual = get_actual_results(home_goals, away_goals)

            baseline = get_baseline(
                cursor,
                competition,
                match_date,
            )

            if baseline is None:
                skipped += 1
                continue

            for market in MARKETS:
                model_results[market].append(
                    (actual[market], probabilities[market])
                )

                baseline_results[market].append(
                    (actual[market], baseline[market])
                )

            tested += 1

        except Exception as error:
            skipped += 1

            # On ignore les erreurs normales de début de saison
            if "Historique insuffisant" not in str(error):
                if skipped <= 30:
                    import traceback

                    print(
                        f"\nERREUR À ANALYSER - Match {match_id} "
                        f"({competition}, {match_date})"
                    )
                    print(f"{type(error).__name__}: {error}")
                    traceback.print_exc()

    connection.close()

    # ======================================
    # AFFICHAGE DES RÉSULTATS
    # ======================================

    print("\n==========================================")
    print(" RÉSULTATS DE LA VALIDATION")
    print("==========================================")
    print(f"Matchs testés : {tested}")
    print(f"Matchs ignorés : {skipped}")

    print("\nBrier : plus bas = meilleur")
    print("Log Loss : plus bas = meilleur")
    print("Accuracy : plus haut = meilleur")

    for market in MARKETS:
        model = calculate_metrics(model_results[market])
        baseline = calculate_metrics(baseline_results[market])

        print(f"\n--- {market} ---")

        if model is None or baseline is None:
            print("Pas assez de données.")
            continue

        print(
            f"MODÈLE   | Brier: {model['brier']:.4f} "
            f"| Log Loss: {model['log_loss']:.4f} "
            f"| Accuracy: {model['accuracy'] * 100:.1f}%"
        )

        print(
            f"BASELINE | Brier: {baseline['brier']:.4f} "
            f"| Log Loss: {baseline['log_loss']:.4f} "
            f"| Accuracy: {baseline['accuracy'] * 100:.1f}%"
        )

        if model["brier"] < baseline["brier"]:
            print("Brier : le modèle fait mieux que la baseline.")
        else:
            print("Brier : la baseline fait mieux ou égal.")

        if model["log_loss"] < baseline["log_loss"]:
            print("Log Loss : le modèle fait mieux que la baseline.")
        else:
            print("Log Loss : la baseline fait mieux ou égal.")

    print("\n==========================================")
    print(" FIN DE LA VALIDATION")
    print("==========================================")
    print(
        "Attention : ces résultats évaluent la qualité statistique "
        "des probabilités, pas la rentabilité de paris."
    )


if __name__ == "__main__":
    validate_model()
