
"""
Prédictions de matchs avec calibration Platt.

Relie :
- prediction_engine.py
- les calculs de probabilités Poisson
- calibration.py

Retourne les probabilités brutes et calibrées.
"""

import math
from pathlib import Path

from src.statistics import prediction_engine as engine
from src.statistics.calibration import CalibrationRegistry


# --------------------------------------------------
# CONFIGURATION
# --------------------------------------------------

ROOT_DIR = Path(__file__).resolve().parents[2]

CALIBRATOR_DIR = ROOT_DIR / "models" / "calibrators"

MAX_GOALS = 15

MARKETS = [
    "over_1.5",
    "over_2.5",
    "over_3.5",
    "btts"
]


# --------------------------------------------------
# CHARGEMENT DES CALIBRATEURS
# --------------------------------------------------

def load_calibrators():
    """
    Charge les calibrateurs Platt enregistrés.

    Retourne un registre contenant les modèles disponibles.
    """

    registry = CalibrationRegistry()

    registry.load_all(CALIBRATOR_DIR)

    return registry


# --------------------------------------------------
# DISTRIBUTION DE POISSON
# --------------------------------------------------

def poisson_distribution(lam, max_goals=MAX_GOALS):
    """Calcule une distribution de Poisson normalisée."""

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


# --------------------------------------------------
# CALCUL DES MARCHÉS
# --------------------------------------------------

def calculate_market_probabilities(lambda_home, lambda_away):
    """
    Calcule les probabilités brutes :
    Over 1.5, Over 2.5, Over 3.5 et BTTS.
    """

    home = poisson_distribution(lambda_home)
    away = poisson_distribution(lambda_away)

    total_goals = [0.0] * (MAX_GOALS * 2 + 1)

    for home_goals, p_home in enumerate(home):
        for away_goals, p_away in enumerate(away):
            total_goals[home_goals + away_goals] += (
                p_home * p_away
            )

    def over_probability(line):
        return 1.0 - sum(total_goals[:line + 1])

    btts = (1.0 - home[0]) * (1.0 - away[0])

    return {
        "over_1.5": over_probability(1),
        "over_2.5": over_probability(2),
        "over_3.5": over_probability(3),
        "btts": btts
    }


# --------------------------------------------------
# PRÉDICTION COMPLÈTE
# --------------------------------------------------

def predict_calibrated_match(
    cursor,
    home_team_id,
    away_team_id,
    competition,
    as_of_date=None,
    registry=None
):
    """
    Produit une prédiction complète pour un match.

    Paramètres :
    cursor         : curseur SQLite.
    home_team_id   : identifiant de l'équipe à domicile.
    away_team_id   : identifiant de l'équipe à l'extérieur.
    competition    : nom exact de la compétition.
    as_of_date     : date limite des données historiques.
    registry       : registre de calibrateurs facultatif.

    Retour :
    - estimation des buts
    - probabilités brutes
    - probabilités calibrées
    """

    if registry is None:
        registry = load_calibrators()

    # 1. Estimation des buts par le moteur existant.
    prediction = engine.predict_expected_goals(
        cursor,
        home_team_id,
        away_team_id,
        competition,
        as_of_date=as_of_date
    )

    lambda_home = prediction["lambda_home"]
    lambda_away = prediction["lambda_away"]

    # 2. Calcul des probabilités brutes.
    raw_probabilities = calculate_market_probabilities(
        lambda_home,
        lambda_away
    )

    # 3. Application de la calibration.
    calibrated_probabilities = {}

    for market in MARKETS:
        calibrated_probabilities[market] = registry.predict(
            competition,
            market,
            raw_probabilities[market]
        )

    # 4. Résultat complet.
    return {
        "competition": competition,
        "as_of_date": as_of_date,
        "lambda_home": lambda_home,
        "lambda_away": lambda_away,
        "total_expected_goals": lambda_home + lambda_away,
        "raw_probabilities": raw_probabilities,
        "calibrated_probabilities": calibrated_probabilities,
        "calibration_loaded": len(registry.calibrators)
    }


# --------------------------------------------------
# AFFICHAGE
# --------------------------------------------------

def display_calibrated_prediction(result):
    """Affiche les résultats de manière lisible."""

    market_names = {
        "over_1.5": "Over 1.5 buts",
        "over_2.5": "Over 2.5 buts",
        "over_3.5": "Over 3.5 buts",
        "btts": "Les deux équipes marquent"
    }

    print("\n" + "=" * 55)
    print("PRÉDICTION DU MATCH")
    print("=" * 55)

    print(f"Compétition : {result['competition']}")

    if result["as_of_date"]:
        print(f"Données arrêtées au : {result['as_of_date']}")

    print("\nESTIMATION DES BUTS")
    print("-" * 55)

    print(f"Équipe domicile : {result['lambda_home']:.2f}")
    print(f"Équipe extérieure : {result['lambda_away']:.2f}")
    print(f"Total attendu : {result['total_expected_goals']:.2f}")

    print("\nPROBABILITÉS")
    print("-" * 55)

    for market, name in market_names.items():

        raw = result["raw_probabilities"][market]
        calibrated = result["calibrated_probabilities"][market]

        print(f"\n{name}")
        print(f"  Probabilité brute : {raw:.2%}")
        print(f"  Probabilité calibrée : {calibrated:.2%}")

    print("\n" + "=" * 55)
