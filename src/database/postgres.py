
"""PostgreSQL connection helpers for Supabase and local PostgreSQL.

DATABASE_TARGET=local selects the local database.
By default, the application continues to use Supabase.
Credentials must never be committed to the repository.
"""
from __future__ import annotations

import os
from contextlib import contextmanager


def _get_secrets():
    """Read Streamlit secrets without exposing their values."""
    try:
        import streamlit as st
        return st.secrets
    except Exception:
        return {}


def get_database_target() -> str:
    """Return the active database target without exposing credentials."""
    secrets = _get_secrets()
    database = secrets.get("database", {})
    target = os.environ.get(
        "DATABASE_TARGET",
        database.get("target", "supabase"),
    )
    target = str(target).strip().lower()

    if target not in {"local", "supabase"}:
        raise RuntimeError(
            "DATABASE_TARGET invalide. Valeurs autorisées : "
            "'local' ou 'supabase'."
        )

    return target


def _get_database_target() -> str:
    """Backward-compatible alias for the active database target."""
    return get_database_target()


def connect_postgres():
    """Open a PostgreSQL connection to the selected database."""
    try:
        import psycopg
    except ImportError as error:
        raise RuntimeError(
            "Dépendance manquante : installe psycopg avec "
            "'pip install \"psycopg[binary]>=3.2,<4\"'."
        ) from error

    secrets = _get_secrets()
    database = secrets.get("database", {})
    target = get_database_target()

    if target == "local":
        local = database.get("local", {})
        required = ("host", "port", "dbname", "user", "password")
        missing = [key for key in required if not local.get(key)]

        if missing:
            raise RuntimeError(
                "Configuration PostgreSQL locale incomplète. "
                "Paramètres manquants : " + ", ".join(missing)
            )

        return psycopg.connect(
            host=str(local["host"]),
            port=int(local["port"]),
            dbname=str(local["dbname"]),
            user=str(local["user"]),
            password=str(local["password"]),
            connect_timeout=10,
            application_name="FootballPredictionAI",
        )

    url = os.environ.get("SUPABASE_DB_URL") or database.get("url")

    if not url:
        raise RuntimeError(
            "Connexion Supabase non configurée. Définis "
            "SUPABASE_DB_URL ou [database].url dans "
            ".streamlit/secrets.toml."
        )

    return psycopg.connect(
        str(url),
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
                    (SELECT COUNT(*) FROM public.prediction_history)
                        AS predictions
                """
            )
            counts = cursor.fetchone()

            cursor.execute(
                """
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = 'public'
                  AND table_name IN (
                      'teams', 'matches', 'prediction_history'
                  )
                ORDER BY table_name
                """
            )
            tables = [row[0] for row in cursor.fetchall()]

    expected = {"teams", "matches", "prediction_history"}
    if set(tables) != expected:
        raise RuntimeError(
            "Schéma PostgreSQL incomplet. Tables trouvées : "
            + ", ".join(tables)
        )

    return {
        "teams": counts[0],
        "matches": counts[1],
        "predictions": counts[2],
        "tables": tables,
    }
