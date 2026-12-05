"""Persist match predictions and settle them when final scores arrive."""
import json
from datetime import datetime, timezone


MARKETS = ("over_1.5", "over_2.5", "over_3.5", "btts")


def ensure_prediction_history_schema(connection):
    """Create the prediction history table if it does not exist yet."""
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS prediction_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            competition TEXT NOT NULL,
            home_team TEXT NOT NULL,
            away_team TEXT NOT NULL,
            as_of_date TEXT,
            lambda_home REAL NOT NULL,
            lambda_away REAL NOT NULL,
            raw_probabilities_json TEXT NOT NULL,
            calibrated_probabilities_json TEXT NOT NULL,
            bookmaker_odds_json TEXT NOT NULL,
            actual_home_goals INTEGER,
            actual_away_goals INTEGER,
            outcomes_json TEXT,
            profit_units_json TEXT,
            settled_at TEXT,
            FOREIGN KEY(match_id) REFERENCES matches(id)
        )
        """
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_prediction_history_match "
        "ON prediction_history(match_id)"
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_prediction_history_created "
        "ON prediction_history(created_at)"
    )
    connection.commit()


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
    odds = {
        market: float(value)
        for market, value in bookmaker_odds.items()
        if value is not None and float(value) > 1.0
    }
    cursor = connection.execute(
        """
        INSERT INTO prediction_history (
            match_id, created_at, competition, home_team, away_team,
            as_of_date, lambda_home, lambda_away,
            raw_probabilities_json, calibrated_probabilities_json,
            bookmaker_odds_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            int(match_id),
            datetime.now(timezone.utc).isoformat(timespec="seconds"),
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
    connection.commit()
    return cursor.lastrowid


def settle_finished_predictions(connection):
    """
    Settle all stored forecasts whose match now has a final score.
    Profit is expressed in units for a flat one-unit stake per recorded price.
    """
    ensure_prediction_history_schema(connection)
    rows = connection.execute(
        """
        SELECT p.id, p.bookmaker_odds_json, m.home_goals, m.away_goals
        FROM prediction_history AS p
        JOIN matches AS m ON m.id = p.match_id
        WHERE p.settled_at IS NULL
          AND m.home_goals IS NOT NULL
          AND m.away_goals IS NOT NULL
        """
    ).fetchall()

    settled = 0
    settled_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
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
        for market, won in outcomes.items():
            price = odds.get(market)
            if price is not None and float(price) > 1.0:
                profits[market] = round(float(price) - 1.0, 6) if won else -1.0

        connection.execute(
            """
            UPDATE prediction_history
            SET actual_home_goals = ?,
                actual_away_goals = ?,
                outcomes_json = ?,
                profit_units_json = ?,
                settled_at = ?
            WHERE id = ? AND settled_at IS NULL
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
        settled += 1

    connection.commit()
    return settled
