"""Shared daily and per-minute quota ledger for API-Football.

The ledger lives in local PostgreSQL so every local script consumes the same
budget. The schema is installed explicitly with the SQL migration.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from src.database.postgres import get_database_target, postgres_connection

PROVIDER = "api-football"
DAILY_BUDGET = 90  # Keep 10 requests in reserve on the 100-request free plan.
MINUTE_BUDGET = 8  # Keep 2 requests in reserve on the 10-requests/minute limit.


class ApiQuotaError(RuntimeError):
    """Base error for API quota tracking."""


class ApiQuotaNotInitialized(ApiQuotaError):
    """Raised when today's quota baseline has not been initialized."""


class ApiQuotaExceeded(ApiQuotaError):
    """Raised when the shared daily request budget has been exhausted."""


class ApiRateLimitExceeded(ApiQuotaError):
    """Raised when the shared rolling per-minute budget has been exhausted."""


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


def _retry_after_seconds(window_started_at: datetime) -> int:
    if window_started_at.tzinfo is None:
        window_started_at = window_started_at.replace(tzinfo=timezone.utc)
    elapsed = (datetime.now(timezone.utc) - window_started_at).total_seconds()
    return max(1, int(60 - elapsed) + 1)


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
                           last_endpoint, updated_at, minute_requests_used,
                           minute_window_started_at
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
            "minute_requests_used": None,
            "minute_limit": MINUTE_BUDGET,
            "minute_remaining": None,
            "last_endpoint": None,
            "updated_at": None,
        }

    used, baseline, limit, endpoint, updated_at, minute_used, minute_started = row
    if minute_started is not None:
        minute_age = (datetime.now(timezone.utc) - (
            minute_started.replace(tzinfo=timezone.utc)
            if minute_started.tzinfo is None else minute_started
        )).total_seconds()
        if minute_age >= 60:
            minute_used = 0

    return {
        "provider": PROVIDER,
        "usage_date": today.isoformat(),
        "initialized": True,
        "requests_used": int(used),
        "baseline_requests": int(baseline),
        "daily_limit": int(limit),
        "remaining": max(0, int(limit) - int(used)),
        "minute_requests_used": int(minute_used),
        "minute_limit": MINUTE_BUDGET,
        "minute_remaining": max(0, MINUTE_BUDGET - int(minute_used)),
        "last_endpoint": endpoint,
        "updated_at": updated_at.isoformat() if updated_at else None,
    }


def reserve_api_call(endpoint: str) -> dict[str, int]:
    """Atomically reserve one request under both shared limits.

    The rolling 60-second limiter is intentionally stricter than the free
    provider limit. Failed HTTP/network attempts still consume a reservation.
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
                        minute_requests_used = CASE
                            WHEN minute_window_started_at <= NOW() - INTERVAL '1 minute'
                                THEN 1
                            ELSE minute_requests_used + 1
                        END,
                        minute_window_started_at = CASE
                            WHEN minute_window_started_at <= NOW() - INTERVAL '1 minute'
                                THEN NOW()
                            ELSE minute_window_started_at
                        END,
                        last_endpoint = %s,
                        updated_at = NOW()
                    WHERE provider = %s
                      AND usage_date = %s
                      AND requests_used < daily_limit
                      AND (
                          minute_window_started_at <= NOW() - INTERVAL '1 minute'
                          OR minute_requests_used < %s
                      )
                    RETURNING requests_used, daily_limit, minute_requests_used
                    """,
                    (endpoint, PROVIDER, today, MINUTE_BUDGET),
                )
                row = cursor.fetchone()

                if row is None:
                    cursor.execute(
                        """
                        SELECT requests_used, daily_limit, minute_requests_used,
                               minute_window_started_at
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
                    if int(current[0]) >= int(current[1]):
                        raise ApiQuotaExceeded(
                            f"Budget API-Football atteint : {current[0]}/{current[1]} "
                            "requêtes réservées aujourd'hui (UTC). Reprise demain."
                        )
                    retry_after = _retry_after_seconds(current[3])
                    raise ApiRateLimitExceeded(
                        f"Limite interne de {MINUTE_BUDGET} requêtes par minute "
                        f"atteinte. Attends environ {retry_after} seconde(s) avant "
                        "de relancer."
                    )

                connection.commit()
    except Exception as error:
        if _missing_table_error(error):
            raise ApiQuotaNotInitialized(
                "La table de quota API-Football n'existe pas encore. "
                "Applique scripts/migrations/001_api_request_usage.sql."
            ) from error
        raise

    return {
        "requests_used": int(row[0]),
        "daily_limit": int(row[1]),
        "minute_requests_used": int(row[2]),
    }


def reconcile_provider_quota(provider_limit: int, provider_remaining: int) -> None:
    """Reconcile the ledger with API-Football's daily response headers."""
    _require_local_database()
    provider_limit = int(provider_limit)
    provider_remaining = int(provider_remaining)
    if provider_limit <= 0 or provider_remaining < 0:
        return

    provider_used = max(0, provider_limit - provider_remaining)
    today = _today_utc()
    with postgres_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE public.api_request_usage
                SET requests_used = GREATEST(requests_used, %s),
                    daily_limit = LEAST(daily_limit, %s, %s),
                    updated_at = NOW()
                WHERE provider = %s AND usage_date = %s
                """,
                (provider_used, DAILY_BUDGET, provider_limit, PROVIDER, today),
            )
        connection.commit()
