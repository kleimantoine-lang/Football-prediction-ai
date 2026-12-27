"""Pure helpers for calibrated goal-market proposals and bookmaker price checks."""
import math


def keep_only_calibrated_probabilities(probabilities, registry, competition):
    """Keep only markets with a fitted calibrator for the selected competition."""
    if not isinstance(probabilities, dict):
        return {}
    if not registry or not isinstance(getattr(registry, "calibrators", None), dict):
        return {}

    competition_key = str(competition).strip()
    calibrated = {}
    for market, probability in probabilities.items():
        key = (competition_key, str(market).strip().lower())
        calibrator = registry.calibrators.get(key)
        if calibrator is not None and getattr(calibrator, "is_fitted", False):
            calibrated[market] = probability
    return calibrated


def calculate_value_metrics(probability, bookmaker_odds):
    """Compare a calibrated probability with an explicitly entered decimal price."""
    try:
        probability = float(probability)
        bookmaker_odds = float(bookmaker_odds)
    except (TypeError, ValueError):
        raise ValueError("Probabilité et cote doivent être numériques.") from None

    if not math.isfinite(probability) or not 0 < probability < 1:
        raise ValueError("La probabilité doit être strictement comprise entre 0 et 1.")
    if not math.isfinite(bookmaker_odds) or bookmaker_odds <= 1:
        raise ValueError("La cote décimale doit être supérieure à 1.")

    implied_probability = 1.0 / bookmaker_odds
    fair_odds = 1.0 / probability
    expected_value = probability * bookmaker_odds - 1.0
    return {
        "bookmaker_odds": bookmaker_odds,
        "model_probability": probability,
        "implied_probability": implied_probability,
        "fair_odds": fair_odds,
        "probability_edge": probability - implied_probability,
        "expected_value": expected_value,
        "value_label": (
            "EV positive (théorique)" if expected_value > 0
            else "EV nulle" if math.isclose(expected_value, 0.0, abs_tol=1e-12)
            else "EV négative"
        ),
    }


def compare_bookmaker_prices(probability, bookmaker_odds):
    """Compare only real prices entered by the user; blank values are ignored."""
    comparisons = {}
    for bookmaker, price in (bookmaker_odds or {}).items():
        if price is None or (isinstance(price, str) and not price.strip()):
            continue
        try:
            numeric_price = float(price)
        except (TypeError, ValueError):
            raise ValueError(f"Cote invalide pour {bookmaker}.") from None
        if numeric_price <= 1:
            continue
        comparisons[str(bookmaker)] = calculate_value_metrics(
            probability, numeric_price
        )

    if not comparisons:
        return {"bookmakers": {}, "best_bookmaker": None, "best_price": None}

    best_bookmaker = max(
        comparisons, key=lambda name: comparisons[name]["bookmaker_odds"]
    )
    return {
        "bookmakers": comparisons,
        "best_bookmaker": best_bookmaker,
        "best_price": comparisons[best_bookmaker]["bookmaker_odds"],
    }


def build_goal_proposals(probabilities):
    """Build the four goal scenarios from calibrated model outputs only."""
    if not isinstance(probabilities, dict):
        return []

    markets = (
        ("over_3.5", "Plus de 3,5 buts", "Scénario très ouvert : au moins 4 buts."),
        ("over_2.5", "Plus de 2,5 buts", "Il faut au moins 3 buts dans la rencontre."),
        ("btts", "Les deux équipes marquent", "Chaque équipe doit inscrire au moins un but."),
        ("over_1.5", "Plus de 1,5 but", "Il faut au moins 2 buts dans la rencontre."),
    )
    proposals = []
    for key, label, explanation in markets:
        try:
            probability = float(probabilities.get(key))
        except (TypeError, ValueError):
            continue
        if not math.isfinite(probability) or not 0 < probability < 1:
            continue

        loss_probability = 1.0 - probability
        if probability < 0.25:
            risk = "Très élevé"
        elif probability < 0.40:
            risk = "Élevé"
        elif probability < 0.60:
            risk = "Intermédiaire"
        else:
            risk = "Modéré"

        proposals.append({
            "market": key,
            "label": label,
            "explanation": explanation,
            "probability": probability,
            "loss_probability": loss_probability,
            "fair_odds": 1.0 / probability,
            "risk": risk,
        })

    return sorted(proposals, key=lambda item: item["fair_odds"], reverse=True)
