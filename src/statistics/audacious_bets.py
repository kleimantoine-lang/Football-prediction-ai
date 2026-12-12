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


def build_goal_proposals(probabilities):
    """Build match-specific goal scenarios from calibrated model outputs only."""
    markets = (
        ("over_3.5", "Plus de 3,5 buts", "Scénario de match très ouvert : au moins 4 buts."),
        ("over_2.5", "Plus de 2,5 buts", "Il faut au moins 3 buts dans la rencontre."),
        ("btts", "Les deux équipes marquent", "Chaque équipe doit inscrire au moins un but."),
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
        else:
            risk = "Intermédiaire"
        proposals.append({
            "market": key,
            "label": label,
            "explanation": explanation,
            "probability": probability,
            "risk": risk,
        })
    return sorted(proposals, key=lambda item: item["probability"])


