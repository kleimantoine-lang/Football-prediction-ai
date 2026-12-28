"""Persistence helpers for the manual prediction-performance workflow.

The new workflow stores results separately from legacy prediction settlement
columns. Existing prediction snapshots and match scores are never rewritten.
"""
import json
from datetime import datetime, timezone

MARKET_THRESHOLDS = {
    "over_1.5": 0.80,
    "over_2.5": 0.70,
    "over_3.5": 0.55,
    "btts": 0.70,
}
MARKET_LABELS = {
    "over_1.5": "Over 1,5",
    "over_2.5": "Over 2,5",
    "over_3.5": "Over 3,5",
    "btts": "BTTS",
}
TRACKING_START_DATE = "2026-12-28"


def calculate_market_outcomes(home_goals, away_goals):
    """Return the four binary goal-market outcomes for a final score."""
    home_goals = int(home_goals)
    away_goals = int(away_goals)
    if home_goals < 0 or away_goals < 0:
        raise ValueError("Un score ne peut pas contenir de buts négatifs.")
    total = home_goals + away_goals
    return {
        "over_1.5": int(total >= 2),
        "over_2.5": int(total >= 3),
        "over_3.5": int(total >= 4),
        "btts": int(home_goals > 0 and away_goals > 0),
    }


def select_markets(probabilities, thresholds=None):
    """Return immutable threshold decisions for the supplied snapshot."""
    thresholds = thresholds or MARKET_THRESHOLDS
    selected = {}
    for market, threshold in thresholds.items():
        probability = probabilities.get(market)
        if probability is not None:
            selected[market] = float(probability) >= float(threshold)
    return selected


def _json_object(value):
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            return json.loads(value or "{}")
        except json.JSONDecodeError:
            return {}
    return {}


def ensure_performance_schema(connection):
    """Create only the two additive tables used by manual performance tracking."""
    with connection.cursor() as cursor:
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS public.prediction_performance_results (
                prediction_id BIGINT PRIMARY KEY
                    REFERENCES public.prediction_history(id) ON DELETE CASCADE,
                actual_home_goals INTEGER NOT NULL CHECK (actual_home_goals >= 0),
                actual_away_goals INTEGER NOT NULL CHECK (actual_away_goals >= 0),
                outcomes_json JSONB NOT NULL,
                thresholds_json JSONB NOT NULL,
                recorded_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
            """
        )
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS public.prediction_performance_corrections (
                id BIGSERIAL PRIMARY KEY,
                prediction_id BIGINT NOT NULL
                    REFERENCES public.prediction_history(id) ON DELETE CASCADE,
                previous_home_goals INTEGER NOT NULL,
                previous_away_goals INTEGER NOT NULL,
                new_home_goals INTEGER NOT NULL,
                new_away_goals INTEGER NOT NULL,
                corrected_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
            """
        )
        cursor.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_prediction_performance_recorded_at
            ON public.prediction_performance_results (recorded_at)
            """
        )
    connection.commit()


def record_manual_score(connection, prediction_id, home_goals, away_goals):
    """Save a user-entered final score and its threshold snapshot once."""
    home_goals = int(home_goals)
    away_goals = int(away_goals)
    outcomes = calculate_market_outcomes(home_goals, away_goals)
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT p.calibrated_probabilities_json, m.status,
                   m.home_goals, m.away_goals
            FROM public.prediction_history AS p
            JOIN public.matches AS m ON m.id = p.match_id
            WHERE p.id = %s AND p.created_at >= %s::date
            FOR SHARE OF p, m
            """,
            (int(prediction_id), TRACKING_START_DATE),
        )
        row = cursor.fetchone()
        if row is None:
            raise ValueError(
                "Cette prédiction n'appartient pas au nouveau suivi "
                "débuté le 28/12/2026."
            )
        finished_statuses = {"finished", "ft", "aet", "pen", "completed", "complete"}
        status = str(row[1] or "").strip().lower()
        if status not in finished_statuses or row[2] is None or row[3] is None:
            raise ValueError(
                "Le match doit être terminé et son score final doit être "
                "disponible dans la base avant toute saisie."
            )
        probabilities = _json_object(row[0])
        thresholds = {
            market: MARKET_THRESHOLDS[market]
            for market in MARKET_THRESHOLDS
            if market in probabilities
        }
        cursor.execute(
            """
            INSERT INTO public.prediction_performance_results (
                prediction_id, actual_home_goals, actual_away_goals,
                outcomes_json, thresholds_json
            )
            VALUES (%s, %s, %s, %s::jsonb, %s::jsonb)
            ON CONFLICT (prediction_id) DO NOTHING
            RETURNING prediction_id
            """,
            (
                int(prediction_id),
                home_goals,
                away_goals,
                json.dumps(outcomes, sort_keys=True),
                json.dumps(thresholds, sort_keys=True),
            ),
        )
        inserted = cursor.fetchone()
    connection.commit()
    if inserted is None:
        raise ValueError("Le score de cette prédiction a déjà été enregistré.")
    return outcomes


def correct_manual_score(connection, prediction_id, home_goals, away_goals):
    """Correct a score while keeping an append-only correction record."""
    home_goals = int(home_goals)
    away_goals = int(away_goals)
    outcomes = calculate_market_outcomes(home_goals, away_goals)
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT actual_home_goals, actual_away_goals
            FROM public.prediction_performance_results
            WHERE prediction_id = %s
            FOR UPDATE
            """,
            (int(prediction_id),),
        )
        previous = cursor.fetchone()
        if previous is None:
            raise ValueError("Aucun score enregistré pour cette prédiction.")
        if previous == (home_goals, away_goals):
            raise ValueError("Le nouveau score est identique au score actuel.")
        cursor.execute(
            """
            INSERT INTO public.prediction_performance_corrections (
                prediction_id, previous_home_goals, previous_away_goals,
                new_home_goals, new_away_goals
            ) VALUES (%s, %s, %s, %s, %s)
            """,
            (
                int(prediction_id), int(previous[0]), int(previous[1]),
                home_goals, away_goals,
            ),
        )
        cursor.execute(
            """
            UPDATE public.prediction_performance_results
            SET actual_home_goals = %s,
                actual_away_goals = %s,
                outcomes_json = %s::jsonb,
                updated_at = %s
            WHERE prediction_id = %s
            """,
            (
                home_goals,
                away_goals,
                json.dumps(outcomes, sort_keys=True),
                datetime.now(timezone.utc),
                int(prediction_id),
            ),
        )
    connection.commit()
    return outcomes
