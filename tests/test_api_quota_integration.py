"""Integration tests for the PostgreSQL-backed API-Football quota ledger.

These tests ONLY run against a dedicated database named football_prediction_test.
Set FOOTBALL_TEST_DATABASE_URL to enable them. They never fall back to the
application's local/prod database configuration.
"""
from __future__ import annotations

import os
import unittest
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import psycopg
from psycopg.conninfo import conninfo_to_dict

from src.api.quota import (
    ApiQuotaExceeded,
    ApiRateLimitExceeded,
    get_daily_usage,
    reconcile_provider_quota,
    reserve_api_call,
)

TEST_DATABASE_ENV = "FOOTBALL_TEST_DATABASE_URL"
REQUIRED_TEST_DATABASE = "football_prediction_test"


def _test_database_dsn() -> str:
    """Return a DSN only when an explicitly isolated test DB is configured."""
    dsn = os.environ.get(TEST_DATABASE_ENV, "").strip()
    if not dsn:
        raise RuntimeError(
            f"{TEST_DATABASE_ENV} is not set; PostgreSQL integration tests "
            "require a dedicated database and will not use application secrets."
        )

    try:
        options = conninfo_to_dict(dsn)
    except Exception as error:
        raise RuntimeError(f"{TEST_DATABASE_ENV} is not a valid PostgreSQL DSN.") from error

    if options.get("dbname") != REQUIRED_TEST_DATABASE:
        raise RuntimeError(
            f"Refusing to run quota integration tests: database must be "
            f"{REQUIRED_TEST_DATABASE!r}, not {options.get('dbname')!r}."
        )
    return dsn


@contextmanager
def test_connection():
    """Open a connection to the explicitly configured isolated test database."""
    with psycopg.connect(_test_database_dsn()) as connection:
        yield connection


class ApiQuotaIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            _test_database_dsn()
        except RuntimeError as error:
            raise unittest.SkipTest(str(error)) from error

        migration = (
            Path(__file__).resolve().parents[1]
            / "scripts"
            / "migrations"
            / "001_api_request_usage.sql"
        )
        with test_connection() as connection:
            with connection.cursor() as cursor:
                for statement in migration.read_text(encoding="utf-8").split(";"):
                    if statement.strip():
                        cursor.execute(statement)

    def setUp(self):
        self.target_patch = patch(
            "src.api.quota.get_database_target", return_value="local"
        )
        self.connection_patch = patch(
            "src.api.quota.postgres_connection", side_effect=test_connection
        )
        self.target_patch.start()
        self.connection_patch.start()

        today = datetime.now(timezone.utc).date()
        with test_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "DELETE FROM public.api_request_events WHERE provider = 'api-football'"
                )
                cursor.execute(
                    "DELETE FROM public.api_request_usage WHERE provider = 'api-football'"
                )
                cursor.execute(
                    """
                    INSERT INTO public.api_request_usage (
                        provider, usage_date, requests_used,
                        baseline_requests, daily_limit, last_endpoint
                    )
                    VALUES ('api-football', %s, 0, 0, 90, 'test baseline')
                    """,
                    (today,),
                )

    def tearDown(self):
        self.connection_patch.stop()
        self.target_patch.stop()

    def test_daily_budget_blocks_request_91(self):
        today = datetime.now(timezone.utc).date()
        with test_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE public.api_request_usage
                    SET requests_used = 89
                    WHERE provider = 'api-football' AND usage_date = %s
                    """,
                    (today,),
                )

        result = reserve_api_call("fixtures")
        self.assertEqual(result["requests_used"], 90)
        with self.assertRaises(ApiQuotaExceeded):
            reserve_api_call("fixtures")

    def test_rolling_minute_budget_blocks_ninth_request(self):
        for _ in range(8):
            reserve_api_call("fixtures")

        with self.assertRaises(ApiRateLimitExceeded):
            reserve_api_call("fixtures")

    def test_provider_headers_reconcile_daily_usage(self):
        reconcile_provider_quota(provider_limit=100, provider_remaining=73)
        usage = get_daily_usage()

        self.assertEqual(usage["requests_used"], 27)
        self.assertEqual(usage["daily_limit"], 90)

    def test_usage_reports_both_limits(self):
        reserve_api_call("fixtures")
        usage = get_daily_usage()

        self.assertTrue(usage["initialized"])
        self.assertEqual(usage["requests_used"], 1)
        self.assertEqual(usage["minute_requests_used"], 1)
        self.assertEqual(usage["minute_remaining"], 7)


if __name__ == "__main__":
    unittest.main()
