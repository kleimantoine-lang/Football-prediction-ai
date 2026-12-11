"""Shared daily quota ledger for API-Football.

The ledger lives in the local PostgreSQL database so every local audit and
future sync script consumes the same daily budget. The schema is installed
explicitly with scripts/migrations/001_api_request_usage.sql.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from src.database.postgres import get_database_target, postgres_connection

PROVIDER = "api-football"
DAILY_BUDGET = 90  # Keep 10 requests in reserve on the 100-request free plan.


class ApiQuotaError(RuntimeError):
    """Base error for API quota tracking."""


class ApiQuotaNotInitialized(ApiQuotaError):
    """Raised when today's quota baseline has not been initialized."""


class ApiQuotaExceeded(ApiQuotaError):
    """Raised when the shared daily request budget has been exhausted."""


def _today_utc():
    return datetime.now(timezone.utc).date()


def _require_local_database() -> None:
    target = get_database_target()
    if target != "local":
        raise RuntimeError(
            "Le compteur API-Football partagé est volontairement centralisé "
            "sur PostgreSQL local. Sélectionne DATABASE_TARGET=local avant "
            "d'exécuter un script API-Football."
        )


def _missing_table_error(error: Exception) -> bool:
    return getattr(error, "sqlstate", None) == "42P01"


def get_daily_usage() -> dict[str, Any]:
    """Return today's UTC quota status without reserving a request."""
    _require_local_database()
    today = _today_utc()
    try:
        with postgres_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT requests_used, baseline_requests, daily_limit,
                           last_endpoint, updated_at
                    FROM public.api_request_usage
                    WHERE provider = %s AND usage_date = %s
                    """,
                    (PROVIDER, today),
                )
                row = cursor.fetchone()
    except Exception as error:
        if _missing_table_error(error):
            raise ApiQuotaNotInitialized(
                "La table de quota API-Football n'existe pas encore. "
                "Applique scripts/migrations/001_api_request_usage.sql."
            ) from error
        raise

    if row is None:
        return {
            "provider": PROVIDER,
            "usage_date": today.isoformat(),
            "initialized": False,
            "requests_used": None,
            "baseline_requests": None,
            "daily_limit": DAILY_BUDGET,
            "remaining": None,
            "last_endpoint": None,
            "updated_at": None,
        }

    used, baseline, limit, endpoint, updated_at = row
    return {
        "provider": PROVIDER,
        "usage_date": today.isoformat(),
        "initialized": True,
        "requests_used": int(used),
        "baseline_requests": int(baseline),
        "daily_limit": int(limit),
        "remaining": max(0, int(limit) - int(used)),
        "last_endpoint": endpoint,
        "updated_at": updated_at.isoformat() if updated_at else None,
    }


def reserve_api_call(endpoint: str) -> dict[str, int]:
    """Atomically reserve one API request before sending it to the provider.

    Failed HTTP/network attempts still consume a reservation, which is the
    conservative behaviour required for a strict daily cap.
    """
    _require_local_database()
    today = _today_utc()
    endpoint = str(endpoint).strip().lstrip("/")[:200] or "unknown"

    try:
        with postgres_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE public.api_request_usage
                    SET requests_used = requests_used + 1,
                        last_endpoint = %s,
                        updated_at = NOW()
                    WHERE provider = %s
                      AND usage_date = %s
                      AND requests_used < daily_limit
                    RETURNING requests_used, daily_limit
                    """,
                    (endpoint, PROVIDER, today),
                )
                row = cursor.fetchone()

                if row is None:
                    cursor.execute(
                        """
                        SELECT requests_used, daily_limit
                        FROM public.api_request_usage
                        WHERE provider = %s AND usage_date = %s
                        """,
                        (PROVIDER, today),
                    )
                    current = cursor.fetchone()
                    connection.commit()
                    if current is None:
                        raise ApiQuotaNotInitialized(
                            "Le quota API-Football n'est pas initialisé pour "
                            "aujourd'hui (UTC). Consulte le compteur API dans "
                            "le tableau de bord du fournisseur, puis lance : "
                            "python scripts/init_api_quota.py --used-today N"
                        )
                    raise ApiQuotaExceeded(
                        f"Budget API-Football atteint : {current[0]}/{current[1]} "
                        "requêtes réservées aujourd'hui (UTC). Reprise demain."
                    )

                connection.commit()
    except Exception as error:
        if _missing_table_error(error):
            raise ApiQuotaNotInitialized(
                "La table de quota API-Football n'existe pas encore. "
                "Applique scripts/migrations/001_api_request_usage.sql."
            ) from error
        raise

    return {"requests_used": int(row[0]), "daily_limit": int(row[1])}
