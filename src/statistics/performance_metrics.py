"""Metrics for evaluating stored goal-market forecasts against final outcomes."""
from __future__ import annotations

import math

MARKETS = ("over_1.5", "over_2.5", "over_3.5", "btts")


def _as_mapping(value):
    """Accept decoded JSON objects and JSON strings from database drivers."""
    import json

    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            return {}
    return value if isinstance(value, dict) else {}


def calculate_market_metrics(predictions, market):
    """Calculate hit rate, Brier score and log loss for one settled market."""
    if market not in MARKETS:
        raise ValueError(f"Marché inconnu : {market}")

    probabilities = []
    outcomes = []
    for prediction in predictions:
        probs = _as_mapping(prediction.get("calibrated_probabilities_json"))
        if not probs:
            probs = _as_mapping(prediction.get("raw_probabilities_json"))
        result = _as_mapping(prediction.get("outcomes_json"))
        try:
            probability = float(probs[market])
            outcome = int(result[market])
        except (KeyError, TypeError, ValueError):
            continue
        if not math.isfinite(probability) or not 0.0 <= probability <= 1.0:
            continue
        if outcome not in (0, 1):
            continue
        probabilities.append(probability)
        outcomes.append(outcome)

    count = len(outcomes)
    if count == 0:
        return {
            "count": 0,
            "hits": 0,
            "hit_rate": None,
            "brier": None,
            "log_loss": None,
        }

    epsilon = 1e-15
    hits = sum(
        (probability >= 0.5) == bool(outcome)
        for probability, outcome in zip(probabilities, outcomes)
    )
    brier = sum(
        (probability - outcome) ** 2
        for probability, outcome in zip(probabilities, outcomes)
    ) / count
    log_loss = -sum(
        outcome * math.log(max(probability, epsilon))
        + (1 - outcome) * math.log(max(1 - probability, epsilon))
        for probability, outcome in zip(probabilities, outcomes)
    ) / count

    return {
        "count": count,
        "hits": hits,
        "hit_rate": hits / count,
        "brier": brier,
        "log_loss": log_loss,
    }
