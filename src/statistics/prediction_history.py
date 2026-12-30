"""Persist prediction snapshots and settle them against PostgreSQL match results."""
import json
from datetime import datetime, timezone

MARKETS = ("over_1.5", "over_2.5", "over_3.5", "btts")


def ensure_prediction_history_schema(connection):
    """Check that the prediction history table exists in the local PostgreSQL database."""
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT 1
            FROM information_schema.tables
            WHERE table_schema = 'public'
              AND table_name = 'prediction_history'
            """
        )
        if cursor.fetchone() is None:
            raise RuntimeError(
                "La table public.prediction_history est absente "
                "de l'unique base PostgreSQL locale."
            )


def save_prediction(
    connection,
    match_id,
    competition,
    home_team,
    away_team,
    as_of_date,
    result,
    bookmaker_odds,
):
    """Store an immutable prediction snapshot before the match is played."""
    ensure_prediction_history_schema(connection)
    match_id = int(match_id)

    # Serialize writers for the same match without requiring a UNIQUE index.
    # This is deliberately safe while legacy duplicate rows still exist.
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s, %s)", (73124521, match_id))
        cursor.execute(
            """
            SELECT id
            FROM public.prediction_history
            WHERE match_id = %s
            ORDER BY created_at, id
            LIMIT 1
            """,
            (match_id,),
        )
        existing = cursor.fetchone()
        if existing is not None:
            connection.commit()  # release the advisory transaction lock
            return int(existing[0])

    # New format: bookmaker -> market -> decimal odds. Keep legacy flat
    # dictionaries readable so older prediction snapshots remain compatible.
    odds = {}
    for bookmaker, markets in bookmaker_odds.items():
        if isinstance(markets, dict):
            clean_markets = {
                market: float(value)
                for market, value in markets.items()
                if value is not None and float(value) > 1.0
            }
            if clean_markets:
                odds[str(bookmaker)] = clean_markets
        elif markets is not None and float(markets) > 1.0:
            odds[str(bookmaker)] = float(markets)
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO public.prediction_history (
                    match_id, created_at, competition, home_team, away_team,
                    as_of_date, lambda_home, lambda_away,
                    raw_probabilities_json, calibrated_probabilities_json,
                    bookmaker_odds_json
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    match_id,
                    datetime.now(timezone.utc),
                    competition,
                    home_team,
                    away_team,
                    as_of_date,
                    float(result["lambda_home"]),
                    float(result["lambda_away"]),
                    json.dumps(result["raw_probabilities"], sort_keys=True),
                    json.dumps(result["calibrated_probabilities"], sort_keys=True),
                    json.dumps(odds, sort_keys=True),
                ),
            )
            prediction_id = cursor.fetchone()[0]
        connection.commit()
        return prediction_id
    except Exception:
        connection.rollback()
        raise


def settle_finished_predictions(connection):
    """Settle stored forecasts whose match now has a final score."""
    ensure_prediction_history_schema(connection)
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT p.id, p.bookmaker_odds_json, m.home_goals, m.away_goals
            FROM public.prediction_history AS p
            JOIN public.matches AS m ON m.id = p.match_id
            WHERE p.settled_at IS NULL
              AND m.status = 'finished'
              AND m.home_goals IS NOT NULL
              AND m.away_goals IS NOT NULL
            """
        )
        rows = cursor.fetchall()

    settled = 0
    settled_at = datetime.now(timezone.utc)
    for prediction_id, odds_json, home_goals, away_goals in rows:
        total_goals = int(home_goals) + int(away_goals)
        outcomes = {
            "over_1.5": int(total_goals >= 2),
            "over_2.5": int(total_goals >= 3),
            "over_3.5": int(total_goals >= 4),
            "btts": int(int(home_goals) > 0 and int(away_goals) > 0),
        }
        odds = json.loads(odds_json or "{}")
        profits = {}
        for bookmaker, markets in odds.items():
            if isinstance(markets, dict):
                bookmaker_profits = {}
                for market, price in markets.items():
                    if market in outcomes and float(price) > 1.0:
                        won = outcomes[market]
                        bookmaker_profits[market] = (
                            round(float(price) - 1.0, 6) if won else -1.0
                        )
                if bookmaker_profits:
                    profits[bookmaker] = bookmaker_profits
            elif bookmaker in outcomes and float(markets) > 1.0:
                # Legacy format: market -> odds.
                won = outcomes[bookmaker]
                profits[bookmaker] = round(float(markets) - 1.0, 6) if won else -1.0

        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE public.prediction_history
                SET actual_home_goals = %s,
                    actual_away_goals = %s,
                    outcomes_json = %s,
                    profit_units_json = %s,
                    settled_at = %s
                WHERE id = %s AND settled_at IS NULL
                """,
                (
                    int(home_goals),
                    int(away_goals),
                    json.dumps(outcomes, sort_keys=True),
                    json.dumps(profits, sort_keys=True),
                    settled_at,
                    prediction_id,
                ),
            )
            settled += cursor.rowcount
    connection.commit()
    return settled
