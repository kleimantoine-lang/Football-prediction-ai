"""Shared daily and rolling per-minute quota ledger for API-Football."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from src.database.postgres import get_database_target, postgres_connection

PROVIDER = "api-football"
DAILY_BUDGET = 90
MINUTE_BUDGET = 8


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
    if get_database_target() != "local":
        raise RuntimeError(
            "Le compteur API-Football partagé est centralisé sur PostgreSQL local. "
            "La configuration doit pointer vers l'unique PostgreSQL local avant d'exécuter un script API-Football."
        )


def _missing_table_error(error: Exception) -> bool:
    return getattr(error, "sqlstate", None) == "42P01"


def _retry_after_seconds(oldest_request_at: datetime) -> int:
    if oldest_request_at.tzinfo is None:
        oldest_request_at = oldest_request_at.replace(tzinfo=timezone.utc)
    elapsed = (datetime.now(timezone.utc) - oldest_request_at).total_seconds()
    return max(1, int(60 - elapsed) + 1)


def get_daily_usage() -> dict[str, Any]:
    """Return daily and rolling 60-second usage without reserving a request."""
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
                cursor.execute(
                    """
                    SELECT COUNT(*)
                    FROM public.api_request_events
                    WHERE provider = %s
                      AND requested_at > NOW() - INTERVAL '1 minute'
                    """,
                    (PROVIDER,),
                )
                minute_used = int(cursor.fetchone()[0])
    except Exception as error:
        if _missing_table_error(error):
            raise ApiQuotaNotInitialized(
                "Les tables de quota API-Football n'existent pas encore. "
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
            "minute_requests_used": minute_used,
            "minute_limit": MINUTE_BUDGET,
            "minute_remaining": max(0, MINUTE_BUDGET - minute_used),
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
        "minute_requests_used": minute_used,
        "minute_limit": MINUTE_BUDGET,
        "minute_remaining": max(0, MINUTE_BUDGET - minute_used),
        "last_endpoint": endpoint,
        "updated_at": updated_at.isoformat() if updated_at else None,
    }


def reserve_api_call(endpoint: str) -> dict[str, int]:
    """Atomically reserve one API request under both shared limits.

    The daily row is locked so simultaneous scripts cannot race past either
    limit. A separate timestamp table enforces a true rolling 60-second cap.
    Failed HTTP/network attempts still consume a reservation.
    """
    _require_local_database()
    today = _today_utc()
    endpoint = str(endpoint).strip().lstrip("/")[:200] or "unknown"

    try:
        with postgres_connection() as connection:
            with connection.cursor() as cursor:
                # Bootstrap today's row automatically. Provider response headers
                # reconcile this local estimate with actual provider usage afterward.
                cursor.execute(
                    """
                    INSERT INTO public.api_request_usage (
                        provider, usage_date, requests_used,
                        baseline_requests, daily_limit, last_endpoint
                    )
                    VALUES (%s, %s, 0, 0, %s, %s)
                    ON CONFLICT (provider, usage_date) DO NOTHING
                    """,
                    (PROVIDER, today, DAILY_BUDGET, "automatic daily baseline"),
                )
                cursor.execute(
                    """
                    SELECT requests_used, daily_limit
                    FROM public.api_request_usage
                    WHERE provider = %s AND usage_date = %s
                    FOR UPDATE
                    """,
                    (PROVIDER, today),
                )
                current = cursor.fetchone()
                if current is None:
                    raise RuntimeError(
                        "Impossible de créer ou lire le compteur quotidien API-Football."
                    )

                if int(current[0]) >= int(current[1]):
                    connection.commit()
                    raise ApiQuotaExceeded(
                        f"Budget API-Football atteint : {current[0]}/{current[1]} "
                        "requêtes réservées aujourd'hui (UTC). Reprise demain."
                    )

                cursor.execute(
                    """
                    DELETE FROM public.api_request_events
                    WHERE provider = %s
                      AND requested_at < NOW() - INTERVAL '1 day'
                    """,
                    (PROVIDER,),
                )
                cursor.execute(
                    """
                    SELECT COUNT(*), MIN(requested_at)
                    FROM public.api_request_events
                    WHERE provider = %s
                      AND requested_at > NOW() - INTERVAL '1 minute'
                    """,
                    (PROVIDER,),
                )
                minute_used, oldest_request_at = cursor.fetchone()
                if int(minute_used) >= MINUTE_BUDGET:
                    connection.commit()
                    retry_after = _retry_after_seconds(oldest_request_at)
                    raise ApiRateLimitExceeded(
                        f"Limite interne de {MINUTE_BUDGET} requêtes sur 60 secondes atteinte. "
                        f"Attends environ {retry_after} seconde(s) avant de relancer."
                    )

                cursor.execute(
                    """
                    INSERT INTO public.api_request_events (provider, requested_at, endpoint)
                    VALUES (%s, NOW(), %s)
                    """,
                    (PROVIDER, endpoint),
                )
                cursor.execute(
                    """
                    UPDATE public.api_request_usage
                    SET requests_used = requests_used + 1,
                        last_endpoint = %s,
                        updated_at = NOW()
                    WHERE provider = %s AND usage_date = %s
                    RETURNING requests_used, daily_limit
                    """,
                    (endpoint, PROVIDER, today),
                )
                updated = cursor.fetchone()
                connection.commit()
    except Exception as error:
        if _missing_table_error(error):
            raise ApiQuotaNotInitialized(
                "Les tables de quota API-Football n'existent pas encore. "
                "Applique scripts/migrations/001_api_request_usage.sql."
            ) from error
        raise

    return {"requests_used": int(updated[0]), "daily_limit": int(updated[1])}


def reconcile_provider_quota(provider_limit: int, provider_remaining: int) -> None:
    """Reconcile the daily ledger with API-Football's response headers."""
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
