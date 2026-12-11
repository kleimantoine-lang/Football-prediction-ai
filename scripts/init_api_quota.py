#!/usr/bin/env python3
"""Initialize today's API-Football quota baseline from the provider dashboard.

Example:
    python scripts/init_api_quota.py --used-today 12

The value must include all API-Football requests already made with this key
during the current UTC day, including calls made outside this project.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.database.postgres import get_database_target, postgres_connection

PROVIDER = "api-football"
DAILY_BUDGET = 90


def main() -> int:
    parser = argparse.ArgumentParser(description="Initialise le compteur API-Football du jour (UTC).")
    parser.add_argument(
        "--used-today",
        type=int,
        required=True,
        help="Nombre de requêtes déjà consommées aujourd'hui selon le tableau de bord API-Football.",
    )
    args = parser.parse_args()

    if args.used_today < 0:
        parser.error("--used-today doit être supérieur ou égal à zéro.")

    if get_database_target() != "local":
        print("ERREUR : sélectionne DATABASE_TARGET=local avant d'initialiser le compteur.")
        return 1

    today = datetime.now(timezone.utc).date()
    try:
        with postgres_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO public.api_request_usage (
                        provider, usage_date, requests_used,
                        baseline_requests, daily_limit, minute_requests_used,
                        minute_window_started_at, last_endpoint
                    )
                    VALUES (%s, %s, %s, %s, %s, 0, NOW(), %s)
                    ON CONFLICT (provider, usage_date) DO NOTHING
                    RETURNING requests_used, daily_limit
                    """,
                    (
                        PROVIDER,
                        today,
                        args.used_today,
                        args.used_today,
                        DAILY_BUDGET,
                        "manual daily baseline",
                    ),
                )
                inserted = cursor.fetchone()
                if inserted is None:
                    cursor.execute(
                        """
                        SELECT requests_used, baseline_requests, daily_limit
                        FROM public.api_request_usage
                        WHERE provider = %s AND usage_date = %s
                        """,
                        (PROVIDER, today),
                    )
                    existing = cursor.fetchone()
                    connection.commit()
                    print(
                        "Compteur déjà initialisé : "
                        f"{existing[0]}/{existing[2]} requêtes "
                        f"(base initiale : {existing[1]}). Aucun changement effectué."
                    )
                    return 0
                connection.commit()
    except Exception as error:
        if getattr(error, "sqlstate", None) == "42P01":
            print(
                "ERREUR : table absente. Applique d'abord "
                "scripts/migrations/001_api_request_usage.sql."
            )
            return 1
        raise

    used, limit = inserted
    remaining = max(0, int(limit) - int(used))
    print(f"Compteur initialisé pour {today.isoformat()} UTC.")
    print(f"Requêtes déjà utilisées : {used}")
    print(f"Budget interne : {limit} | Restant : {remaining}")
    if used >= limit:
        print("Budget atteint : aucun nouvel appel API ne sera autorisé aujourd'hui.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
