"""Pure helpers for match-specific audacious-bet proposals and value checks."""
import json
import math


def _as_object(value):
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value or "{}")
            return parsed if isinstance(parsed, dict) else {}
        except (TypeError, json.JSONDecodeError):
            return {}
    return {}


def extract_recorded_prices(rows):
    """Expand only bookmaker prices actually present in saved snapshots."""
    candidates = []
    for row in rows:
        prediction_id, match_date, competition, home, away, probabilities, odds = row
        probabilities = _as_object(probabilities)
        odds = _as_object(odds)
        for bookmaker, markets in odds.items():
            if not isinstance(markets, dict):
                continue
            for market, price in markets.items():
                try:
                    price = float(price)
                except (TypeError, ValueError):
                    continue
                if not math.isfinite(price) or price <= 1:
                    continue
                candidates.append({
                    "Cote": price,
                    "Bookmaker": str(bookmaker),
                    "Marché": str(market),
                    "Rencontre": f"{home} — {away}",
                    "Championnat": competition,
                    "Date": match_date,
                    "Probabilité enregistrée": probabilities.get(market),
                    "ID analyse": prediction_id,
                })
    return sorted(candidates, key=lambda item: item["Cote"], reverse=True)


def keep_only_calibrated_probabilities(probabilities, registry, competition):
    """Keep probabilities only for markets with a fitted competition calibrator.

    CalibrationRegistry.predict falls back to the raw probability when no
    calibrator exists. This filter prevents those raw values from being
    displayed as calibrated estimates in Paris Audacieux.
    """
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
    """Compare a calibrated probability with an explicitly entered decimal price.

    EV is a theoretical expected return per unit stake: p * odds - 1.
    It is not proof of an exploitable edge; model uncertainty and bookmaker
    margin are not removed by this calculation.
    """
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
        comparisons,
        key=lambda name: comparisons[name]["bookmaker_odds"],
    )
    return {
        "bookmakers": comparisons,
        "best_bookmaker": best_bookmaker,
        "best_price": comparisons[best_bookmaker]["bookmaker_odds"],
    }


def build_goal_proposals(probabilities):
    """Build match-specific goal scenarios from calibrated model outputs only.

    Fair odds are theoretical references (1 / probability), never bookmaker
    prices. Risk labels describe only the estimated chance that the event loses;
    they do not measure model uncertainty or guarantee a profitable bet.
    """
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
        value = probabilities.get(key)
        try:
            probability = float(value)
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

    # Put the lowest-probability (highest theoretical odds) scenarios first.
    return sorted(proposals, key=lambda item: item["fair_odds"], reverse=True)


def market_data_is_publishable(
    match_level_fields,
    player_level_fields,
    player_field_coverage=None,
):
    """Fail closed: only match-level source fields can publish match markets.

    Player aggregates are insufficient for team match totals: missing player
    values and unknown future lineups can undercount the match.
    """
    match_level_fields = set(match_level_fields or ())
    player_level_fields = set(player_level_fields or ())
    coverage = player_field_coverage or {}
    return {
        "cards": bool(match_level_fields.intersection({
            "home_yellow_cards", "away_yellow_cards",
            "home_red_cards", "away_red_cards",
            "home_cards", "away_cards",
        })),
        "shots": bool(match_level_fields.intersection({
            "home_total_shots", "away_total_shots",
            "home_shots", "away_shots",
            "home_shots_on_target", "away_shots_on_target",
        })),
        "player_shots_diagnostic": {
            field: {
                "known": int(values.get("known", 0)),
                "unknown": int(values.get("unknown", 0)),
                "complete": int(values.get("unknown", 0)) == 0
                    and int(values.get("known", 0)) > 0,
            }
            for field, values in coverage.items()
        },
        "player_fields_detected": sorted(player_level_fields),
    }
