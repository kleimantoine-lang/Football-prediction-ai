#!/usr/bin/env python3
"""Read-only coverage and consistency audit for the local football database."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.database.postgres import get_database_target, postgres_connection


OPTIONAL_TABLES = (
    "prediction_history",
    "player_match_stats",
    "player_predictions",
    "player_prediction_odds",
    "player_prediction_results",
    "player_model_runs",
    "api_request_usage",
    "api_request_events",
)


def _table_exists(cursor, table_name: str) -> bool:
    cursor.execute(
        """
        SELECT EXISTS (
            SELECT 1
            FROM information_schema.tables
            WHERE table_schema = 'public' AND table_name = %s
        )
        """,
        (table_name,),
    )
    return bool(cursor.fetchone()[0])


def _row_count(cursor, table_name: str) -> int:
    # Identifiers come only from the fixed OPTIONAL_TABLES allow-list.
    cursor.execute(f"SELECT COUNT(*) FROM public.{table_name}")
    return int(cursor.fetchone()[0])


def main() -> int:
    if get_database_target() != "local":
        print("[ERREUR] L'audit exige l'unique PostgreSQL local configuré.")
        return 1

    with postgres_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION READ ONLY")

            if not _table_exists(cursor, "matches"):
                raise RuntimeError("La table public.matches est absente.")

            required_columns = {
                "competition", "match_date", "home_team_id", "away_team_id",
                "home_goals", "away_goals", "status",
            }
            cursor.execute(
                """
                SELECT column_name
                FROM information_schema.columns
                WHERE table_schema = 'public' AND table_name = 'matches'
                """
            )
            available_columns = {row[0] for row in cursor.fetchall()}
            missing = sorted(required_columns - available_columns)
            if missing:
                raise RuntimeError(
                    "Colonnes nécessaires absentes de public.matches : "
                    + ", ".join(missing)
                )

            cursor.execute(
                """
                SELECT
                    competition,
                    COUNT(*) AS total,
                    MIN(match_date) AS first_match,
                    MAX(match_date) AS last_match,
                    COUNT(*) FILTER (WHERE status = 'finished') AS finished,
                    COUNT(*) FILTER (
                        WHERE status IS DISTINCT FROM 'finished'
                    ) AS not_finished,
                    COUNT(*) FILTER (
                        WHERE match_date < CURRENT_DATE
                          AND status IS DISTINCT FROM 'finished'
                    ) AS past_not_finished,
                    COUNT(*) FILTER (
                        WHERE match_date >= CURRENT_DATE
                          AND match_date < CURRENT_DATE + 30
                          AND status IS DISTINCT FROM 'finished'
                    ) AS upcoming_30_days,
                    COUNT(*) FILTER (
                        WHERE status = 'finished'
                          AND (home_goals IS NULL OR away_goals IS NULL)
                    ) AS finished_without_score,
                    COUNT(*) FILTER (
                        WHERE status IS DISTINCT FROM 'finished'
                          AND home_goals IS NOT NULL
                          AND away_goals IS NOT NULL
                    ) AS score_without_finished_status
                FROM public.matches
                GROUP BY competition
                ORDER BY competition NULLS LAST
                """
            )
            competition_rows = cursor.fetchall()

            cursor.execute(
                """
                SELECT COUNT(*)
                FROM (
                    SELECT competition, match_date, home_team_id, away_team_id
                    FROM public.matches
                    GROUP BY competition, match_date, home_team_id, away_team_id
                    HAVING COUNT(*) > 1
                ) AS duplicate_groups
                """
            )
            duplicate_groups = int(cursor.fetchone()[0])

            cursor.execute(
                """
                SELECT COUNT(*)
                FROM public.matches
                WHERE home_team_id = away_team_id
                """
            )
            same_team_matches = int(cursor.fetchone()[0])

            optional_counts = {}
            for table_name in OPTIONAL_TABLES:
                if _table_exists(cursor, table_name):
                    optional_counts[table_name] = _row_count(cursor, table_name)

            prediction_settlement = None
            if _table_exists(cursor, "prediction_history"):
                cursor.execute(
                    """
                    SELECT column_name
                    FROM information_schema.columns
                    WHERE table_schema = 'public'
                      AND table_name = 'prediction_history'
                    """
                )
                prediction_columns = {row[0] for row in cursor.fetchall()}
                if "settled_at" in prediction_columns:
                    cursor.execute(
                        """
                        SELECT
                            COUNT(*),
                            COUNT(*) FILTER (WHERE settled_at IS NULL),
                            COUNT(*) FILTER (WHERE settled_at IS NOT NULL)
                        FROM public.prediction_history
                        """
                    )
                    prediction_settlement = cursor.fetchone()

            quota_summary = None
            if _table_exists(cursor, "api_request_usage"):
                cursor.execute(
                    """
                    SELECT requests_used, daily_limit, baseline_requests,
                           last_endpoint, updated_at
                    FROM public.api_request_usage
                    WHERE provider = 'api-football'
                      AND usage_date = (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date
                    """
                )
                quota_summary = cursor.fetchone()

    print("AUDIT COUVERTURE DES MATCHS — LECTURE SEULE")
    print(f"Base ciblée : {get_database_target()}")
    print("\nCouverture par compétition :")
    for row in competition_rows:
        (
            competition, total, first_match, last_match, finished,
            not_finished, past_not_finished, upcoming_30_days,
            finished_without_score, score_without_finished_status,
        ) = row
        print(
            f"- {competition or '(sans compétition)'} : {total} matchs | "
            f"{first_match} → {last_match} | terminés={finished} | "
            f"non terminés={not_finished} | à venir J+30={upcoming_30_days}"
        )
        if past_not_finished:
            print(f"    [ATTENTION] {past_not_finished} match(s) passés non terminés")
        if finished_without_score:
            print(f"    [ATTENTION] {finished_without_score} match(s) terminés sans score complet")
        if score_without_finished_status:
            print(
                "    [ATTENTION] "
                f"{score_without_finished_status} match(s) avec score mais statut non terminé"
            )

    print("\nContrôles globaux :")
    print(f"- Groupes de doublons de matchs : {duplicate_groups}")
    print(f"- Matchs avec la même équipe à domicile et à l'extérieur : {same_team_matches}")

    print("\nVolumes des tables disponibles :")
    for table_name, count in optional_counts.items():
        print(f"- {table_name}: {count}")

    if prediction_settlement is not None:
        total, pending, settled = prediction_settlement
        print(
            "\nHistorique des prédictions : "
            f"{total} total | {pending} en attente de règlement | {settled} réglées"
        )

    if quota_summary is None:
        print("\nQuota API-Football : compteur du jour absent ou non initialisé.")
    else:
        used, limit, baseline, endpoint, updated_at = quota_summary
        print(
            "\nQuota API-Football (compteur local) : "
            f"{used}/{limit} utilisées | base initiale={baseline} | "
            f"dernier endpoint={endpoint or '—'} | mise à jour={updated_at or '—'}"
        )

    print("\n[OK] Audit terminé. Aucune donnée n'a été modifiée.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
