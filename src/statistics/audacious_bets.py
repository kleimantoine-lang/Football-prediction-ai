"""Pure helpers for match-specific audacious-bet proposals."""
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
    if not registry or not isinstance(getattr(registry, "calibrators", None), dict):
        return {}

    competition_key = str(competition).strip()
    calibrated = {}
    for market, probability in (probabilities or {}).items():
        key = (competition_key, str(market).strip().lower())
        calibrator = registry.calibrators.get(key)
        if calibrator is not None and getattr(calibrator, "is_fitted", False):
            calibrated[market] = probability
    return calibrated


def build_goal_proposals(probabilities):
    """Build match-specific goal scenarios from calibrated model outputs only.

    The displayed fair odds are the inverse of the model probability. They are
    theoretical reference prices, never bookmaker odds or a claim of value.
    """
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
            "fair_odds": 1.0 / probability,
            "risk": risk,
        })
    # Priorité aux scénarios les plus risqués / aux cotes justes les plus hautes.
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
