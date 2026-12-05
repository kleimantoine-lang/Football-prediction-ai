"""PostgreSQL connection helpers for the Supabase-hosted database.

The connection string must be provided through SUPABASE_DB_URL or
Streamlit secrets (database.url). Never commit credentials to the repository.
"""
from __future__ import annotations

import os
from contextlib import contextmanager


def _get_database_url() -> str:
    """Read the private PostgreSQL connection string from runtime secrets."""
    url = os.environ.get("SUPABASE_DB_URL")

    if not url:
        try:
            import streamlit as st

            url = st.secrets.get("database", {}).get("url")
        except Exception:
            url = None

    if not url:
        raise RuntimeError(
            "Connexion Supabase non configurée. Définis SUPABASE_DB_URL "
            "ou [database].url dans .streamlit/secrets.toml."
        )

    return str(url)


def connect_postgres():
    """Open a PostgreSQL connection using psycopg 3."""
    try:
        import psycopg
    except ImportError as error:
        raise RuntimeError(
            "Dépendance manquante : installe psycopg avec "
            "'pip install \"psycopg[binary]>=3.2,<4\"'."
        ) from error

    return psycopg.connect(
        _get_database_url(),
        connect_timeout=10,
        application_name="FootballPredictionAI",
    )


@contextmanager
def postgres_connection():
    """Yield a connection and always close it afterwards."""
    connection = connect_postgres()
    try:
        yield connection
    finally:
        connection.close()


def check_database():
    """Return basic row counts and schema checks without modifying data."""
    with postgres_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    (SELECT COUNT(*) FROM public.teams) AS teams,
                    (SELECT COUNT(*) FROM public.matches) AS matches,
                    (SELECT COUNT(*) FROM public.prediction_history) AS predictions
                """
            )
            counts = cursor.fetchone()

            cursor.execute(
                """
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = 'public'
                  AND table_name IN ('teams', 'matches', 'prediction_history')
                ORDER BY table_name
                """
            )
            tables = [row[0] for row in cursor.fetchall()]

    expected = {"teams", "matches", "prediction_history"}
    if set(tables) != expected:
        raise RuntimeError(
            "Schéma Supabase incomplet. Tables trouvées : "
            + ", ".join(tables)
        )

    return {
        "teams": counts[0],
        "matches": counts[1],
        "predictions": counts[2],
        "tables": tables,
    }
