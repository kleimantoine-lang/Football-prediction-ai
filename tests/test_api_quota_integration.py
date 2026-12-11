"""Integration tests for the PostgreSQL-backed API-Football quota ledger."""
from __future__ import annotations

import unittest
from contextlib import contextmanager
from datetime import datetime, timezone
from unittest.mock import patch

import psycopg

from src.api.quota import (
    ApiQuotaExceeded,
    ApiRateLimitExceeded,
    get_daily_usage,
    reconcile_provider_quota,
    reserve_api_call,
)

DB_PARAMS = {
    "host": "127.0.0.1",
    "port": 5432,
    "dbname": "football_prediction",
    "user": "postgres",
    "password": "postgres",
}


@contextmanager
def test_connection():
    with psycopg.connect(**DB_PARAMS) as connection:
        yield connection


class ApiQuotaIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        migration = (
            __import__("pathlib").Path(__file__).resolve().parents[1]
            / "scripts"
            / "migrations"
            / "001_api_request_usage.sql"
        )
        with psycopg.connect(**DB_PARAMS) as connection:
            with connection.cursor() as cursor:
                for statement in migration.read_text(encoding="utf-8").split(";"):
                    if statement.strip():
                        cursor.execute(statement)
            connection.commit()

    def setUp(self):
        self.target_patch = patch("src.api.quota.get_database_target", return_value="local")
        self.connection_patch = patch("src.api.quota.postgres_connection", side_effect=test_connection)
        self.target_patch.start()
        self.connection_patch.start()

        today = datetime.now(timezone.utc).date()
        with psycopg.connect(**DB_PARAMS) as connection:
            with connection.cursor() as cursor:
                cursor.execute("DELETE FROM public.api_request_events WHERE provider = 'api-football'")
                cursor.execute("DELETE FROM public.api_request_usage WHERE provider = 'api-football'")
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
            connection.commit()

    def tearDown(self):
        self.connection_patch.stop()
        self.target_patch.stop()

    def test_daily_budget_blocks_request_91(self):
        today = datetime.now(timezone.utc).date()
        with psycopg.connect(**DB_PARAMS) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE public.api_request_usage
                    SET requests_used = 89
                    WHERE provider = 'api-football' AND usage_date = %s
                    """,
                    (today,),
                )
            connection.commit()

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
