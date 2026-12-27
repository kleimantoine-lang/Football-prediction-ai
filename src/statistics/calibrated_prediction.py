"""
Prédictions de matchs avec calibration Platt.

Relie le moteur statistique, les probabilités de Poisson et la calibration.
Retourne les probabilités ainsi que les statistiques historiques utilisées.
"""

import math
from pathlib import Path

from src.statistics import prediction_engine as engine
from src.statistics.calibration import CalibrationRegistry


ROOT_DIR = Path(__file__).resolve().parents[2]
CALIBRATOR_DIR = ROOT_DIR / "models" / "calibrators"
MAX_GOALS = 15
MARKETS = ["over_1.5", "over_2.5", "over_3.5", "btts"]

# Validation chronologique : 30 % de signal équipe, 70 % de référence championnat.
TEAM_LEAGUE_WEIGHT = 0.30


def blend_team_and_league_lambdas(lambda_home, lambda_away, league_averages, team_weight=TEAM_LEAGUE_WEIGHT):
    """Shrink team-specific expected goals toward historical league averages."""
    if not 0.0 <= team_weight <= 1.0:
        raise ValueError("team_weight doit être compris entre 0 et 1.")
    league_weight = 1.0 - team_weight
    return (
        league_weight * float(league_averages["home"]) + team_weight * float(lambda_home),
        league_weight * float(league_averages["away"]) + team_weight * float(lambda_away),
    )


def calculate_value_bet(probability, bookmaker_odds):
    """
    Compare une probabilité calibrée à une cote décimale bookmaker.

    EV = (probabilité * cote) - 1. Une EV positive est une valeur
    théorique avant prise en compte de l'incertitude du modèle et
    d'éventuelles variations de cote.
    """
    probability = float(probability)
    bookmaker_odds = float(bookmaker_odds)

    if not math.isfinite(probability) or not 0 < probability < 1:
        raise ValueError("La probabilité doit être comprise entre 0 et 1.")
    if not math.isfinite(bookmaker_odds) or bookmaker_odds <= 1:
        raise ValueError("La cote décimale doit être supérieure à 1.")

    implied_probability = 1.0 / bookmaker_odds
    fair_odds = 1.0 / probability
    probability_edge = probability - implied_probability
    expected_value = probability * bookmaker_odds - 1.0

    if expected_value <= 0:
        value_label = "Négative"
    elif expected_value < 0.03:
        value_label = "Marginale"
    elif expected_value < 0.07:
        value_label = "Intéressante"
    else:
        value_label = "Élevée"

    return {
        "bookmaker_odds": bookmaker_odds,
        "model_probability": probability,
        "implied_probability": implied_probability,
        "fair_odds": fair_odds,
        "probability_edge": probability_edge,
        "expected_value": expected_value,
        "value_label": value_label,
    }


def calculate_value_bets(probabilities, bookmaker_odds):
    """Calcule les indicateurs uniquement pour les cotes effectivement saisies."""
    results = {}
    for market, odds in bookmaker_odds.items():
        if odds is None or float(odds) <= 1:
            continue
        if market not in probabilities:
            continue
        results[market] = calculate_value_bet(probabilities[market], odds)
    return results


def load_calibrators():
    """Charge les calibrateurs Platt ; le moteur reste utilisable sans calibrateur."""
    registry = CalibrationRegistry()
    registry_path = CALIBRATOR_DIR / "registry.joblib"
    if registry_path.exists():
        registry.load_all(CALIBRATOR_DIR)
    return registry


def poisson_distribution(lam, max_goals=MAX_GOALS):
    """Calcule une distribution de Poisson normalisée."""
    if lam < 0:
        raise ValueError("Lambda ne peut pas être négatif.")

    probabilities = [
        math.exp(-lam) * (lam ** goals) / math.factorial(goals)
        for goals in range(max_goals + 1)
    ]
    total = sum(probabilities)
    if total <= 0:
        raise ValueError("Distribution de Poisson invalide.")
    return [probability / total for probability in probabilities]


def calculate_score_probabilities(lambda_home, lambda_away):
    """Retourne la distribution des scores exacts, triée du plus probable au moins probable."""
    home = poisson_distribution(lambda_home)
    away = poisson_distribution(lambda_away)
    scores = [
        (home_goals, away_goals, p_home * p_away)
        for home_goals, p_home in enumerate(home)
        for away_goals, p_away in enumerate(away)
    ]

    # La normalisation protège les calculs contre les effets d'une distribution tronquée.
    total = sum(probability for _, _, probability in scores)
    if not math.isfinite(total) or total <= 0:
        raise ValueError("Distribution des scores invalide.")

    normalized = [
        (home_goals, away_goals, probability / total)
        for home_goals, away_goals, probability in scores
    ]
    return sorted(normalized, key=lambda item: item[2], reverse=True)


def calculate_market_probabilities(lambda_home, lambda_away):
    """Calcule les probabilités brutes 1N2, Over/Under et BTTS avec Poisson."""
    scores = calculate_score_probabilities(lambda_home, lambda_away)
    total_goals = [0.0] * (MAX_GOALS * 2 + 1)

    for home_goals, away_goals, probability in scores:
        total_goals[home_goals + away_goals] += probability

    def over_probability(line):
        return sum(
            probability
            for total, probability in enumerate(total_goals)
            if total > line
        )

    return {
        "home_win": sum(p for h, a, p in scores if h > a),
        "draw": sum(p for h, a, p in scores if h == a),
        "away_win": sum(p for h, a, p in scores if h < a),
        "over_1.5": over_probability(1),
        "over_2.5": over_probability(2),
        "over_3.5": over_probability(3),
        "btts": sum(p for h, a, p in scores if h > 0 and a > 0),
    }


def _team_diagnostics(strengths):
    """Expose les moyennes pondérées et les volumes réellement utilisés."""
    general = strengths["general_stats"]
    venue = strengths["venue_stats"]
    return {
        "recent_matches": general["matches"],
        "venue_matches": strengths["venue_matches"],
        "recent_scored": general["scored"],
        "recent_conceded": general["conceded"],
        "venue_scored": venue["scored"] if venue else None,
        "venue_conceded": venue["conceded"] if venue else None,
        "venue_weight": strengths["venue_weight"],
        "general_weight": strengths["general_weight"],
    }


def _data_coverage(home, away, league_matches):
    """
    Classe la couverture des données, pas la probabilité que le pari gagne.
    Seuils explicites basés sur le volume d'historique disponible.
    """
    general_counts = [home["recent_matches"], away["recent_matches"]]
    venue_counts = [home["venue_matches"], away["venue_matches"]]

    if (
        min(general_counts) >= 15
        and min(venue_counts) >= 6
        and league_matches >= 100
    ):
        level = "Élevée"
        explanation = "Au moins 15 matchs récents et 6 matchs dans le même contexte domicile/extérieur pour chaque équipe, avec 100 matchs de championnat."
    elif (
        min(general_counts) >= 10
        and min(venue_counts) >= 4
        and league_matches >= 60
    ):
        level = "Moyenne"
        explanation = "Au moins 10 matchs récents et 4 matchs dans le même contexte domicile/extérieur pour chaque équipe, avec 60 matchs de championnat."
    else:
        level = "Limitée"
        explanation = "L'historique disponible est proche des seuils minimums du moteur ou reste incomplet."

    return {
        "level": level,
        "explanation": explanation,
        "league_matches": league_matches,
    }


def predict_calibrated_match(
    cursor,
    home_team_id,
    away_team_id,
    competition,
    as_of_date=None,
    registry=None,
):
    """Produit une prédiction et détaille les données historiques utilisées."""
    if registry is None:
        registry = load_calibrators()

    prediction = engine.predict_expected_goals(
        cursor,
        home_team_id,
        away_team_id,
        competition,
        as_of_date=as_of_date,
    )

    raw_lambda_home = prediction["lambda_home"]
    raw_lambda_away = prediction["lambda_away"]
    lambda_home, lambda_away = blend_team_and_league_lambdas(
        raw_lambda_home,
        raw_lambda_away,
        prediction["league_averages"],
    )

    raw_probabilities = calculate_market_probabilities(lambda_home, lambda_away)
    score_probabilities = calculate_score_probabilities(lambda_home, lambda_away)
    calibrated_probabilities = {
        market: registry.predict(competition, market, raw_probabilities[market])
        for market in MARKETS
    }

    home_stats = _team_diagnostics(prediction["home_strengths"])
    away_stats = _team_diagnostics(prediction["away_strengths"])
    data_coverage = _data_coverage(
        home_stats,
        away_stats,
        prediction["league_averages"]["matches"],
    )

    return {
        "competition": competition,
        "as_of_date": as_of_date,
        "lambda_home": lambda_home,
        "lambda_away": lambda_away,
        "total_expected_goals": lambda_home + lambda_away,
        "raw_probabilities": raw_probabilities,
        "calibrated_probabilities": calibrated_probabilities,
        "top_scores": score_probabilities[:5],
        "match_outcome_probabilities": {
            "home_win": raw_probabilities["home_win"],
            "draw": raw_probabilities["draw"],
            "away_win": raw_probabilities["away_win"],
        },
        "calibration_loaded": len(registry.calibrators),
        "team_statistics": {
            "home": home_stats,
            "away": away_stats,
        },
        "data_coverage": data_coverage,
    }


def display_calibrated_prediction(result):
    """Affiche les résultats de manière lisible dans un terminal."""
    market_names = {
        "over_1.5": "Over 1.5 buts",
        "over_2.5": "Over 2.5 buts",
        "over_3.5": "Over 3.5 buts",
        "btts": "Les deux équipes marquent",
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
