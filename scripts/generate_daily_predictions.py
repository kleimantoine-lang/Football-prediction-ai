"""Generate one immutable official prediction for each eligible future fixture."""
from __future__ import annotations

import json
from pathlib import Path

from src.database.postgres import postgres_connection
from src.statistics import prediction_engine as engine
from src.statistics.calibrated_prediction import predict_calibrated_match
from src.statistics.calibration import CalibrationRegistry
from src.statistics.prediction_history import save_prediction

ROOT_DIR = Path(__file__).resolve().parents[1]
TRACKING_START_DATE = "2026-12-21"


def load_validated_registry():
    """Load calibrators only when their provenance matches the active engine."""
    registry = CalibrationRegistry()
    artifact = ROOT_DIR / "models" / "calibrators" / "registry.joblib"
    manifest_path = ROOT_DIR / "models" / "calibrators" / "provenance.json"
    if not artifact.exists() or not manifest_path.exists():
        return registry
    with manifest_path.open("r", encoding="utf-8") as file:
        manifest = json.load(file)
    training = manifest.get("training", {})
    if training.get("venue_fallback_policy") != engine.VENUE_FALLBACK_POLICY:
        return registry
    registry.load_all(artifact.parent)
    return registry


def generate_missing_predictions(connection=None, registry=None):
    """Predict future-dated fixtures without an existing prediction snapshot.

    The matches table stores dates, not kickoff timestamps. To avoid recording
    a prediction after a same-day kickoff, this deliberately processes only
    fixtures dated after the database's current date.
    """
    engine.RECENT_MATCHES = 20
    engine.VENUE_WEIGHT = 0.60
    engine.GENERAL_WEIGHT = 0.40
    registry = registry or load_validated_registry()
    owns_connection = connection is None
    if owns_connection:
        connection_context = postgres_connection()
        connection = connection_context.__enter__()
    else:
        connection_context = None

    stats = {"created": 0, "already_exists": 0, "insufficient_data": 0, "errors": 0}
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT m.id, m.match_date, m.competition,
                       home.name, away.name, m.home_team_id, m.away_team_id
                FROM public.matches m
                JOIN public.teams home ON home.id = m.home_team_id
                JOIN public.teams away ON away.id = m.away_team_id
                WHERE m.match_date >= %s::date
                  AND m.match_date > CURRENT_DATE
                  AND m.home_goals IS NULL
                  AND m.away_goals IS NULL
                  AND lower(COALESCE(m.status, 'scheduled'))
                      IN ('scheduled', 'not started', 'timed', '')
                  AND NOT EXISTS (
                      SELECT 1 FROM public.prediction_history p
                      WHERE p.match_id = m.id
                  )
                ORDER BY m.match_date, m.competition, m.id
                """,
                (TRACKING_START_DATE,),
            )
            fixtures = cursor.fetchall()

        for match_id, match_date, competition, home, away, home_id, away_id in fixtures:
            try:
                with connection.cursor() as cursor:
                    result = predict_calibrated_match(
                        cursor=cursor,
                        home_team_id=int(home_id),
                        away_team_id=int(away_id),
                        competition=competition,
                        as_of_date=match_date,
                        registry=registry,
                    )
                prediction_id = save_prediction(
                    connection=connection,
                    match_id=int(match_id),
                    competition=competition,
                    home_team=home,
                    away_team=away,
                    as_of_date=match_date.isoformat(),
                    result=result,
                    bookmaker_odds={},
                )
                if prediction_id is None:
                    stats["already_exists"] += 1
                    print(f"DÉJÀ PRÉSENTE #{match_id} : {home} - {away}")
                else:
                    stats["created"] += 1
                    print(f"PRÉDICTION #{match_id} : {home} - {away} ({match_date})")
            except ValueError as error:
                # A failed SQL statement aborts the PostgreSQL transaction.
                # Roll back before processing the next fixture.
                connection.rollback()
                stats["insufficient_data"] += 1
                print(f"IGNORÉ #{match_id} ({home} - {away}) : {error}")
            except Exception as error:
                connection.rollback()
                stats["errors"] += 1
                print(f"ERREUR #{match_id} ({home} - {away}) : {error}")

        # Count eligible fixtures already covered, including manual snapshots.
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT COUNT(*)
                FROM public.matches m
                WHERE m.match_date >= %s::date
                  AND m.match_date > CURRENT_DATE
                  AND m.home_goals IS NULL AND m.away_goals IS NULL
                  AND lower(COALESCE(m.status, 'scheduled'))
                      IN ('scheduled', 'not started', 'timed', '')
                  AND EXISTS (
                      SELECT 1 FROM public.prediction_history p
                      WHERE p.match_id = m.id
                  )
                """,
                (TRACKING_START_DATE,),
            )
            stats["already_exists"] = int(cursor.fetchone()[0])
        print(f"BILAN DES PRÉDICTIONS AUTOMATIQUES : {stats}")
        return stats
    finally:
        if connection_context is not None:
            connection_context.__exit__(None, None, None)


if __name__ == "__main__":
    generate_missing_predictions()
