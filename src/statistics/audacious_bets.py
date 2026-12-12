"""Pure helpers for the audacious-bets board."""
import json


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
                if price <= 1:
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
