"""Connexion unique à PostgreSQL installé sur la machine locale."""
from __future__ import annotations

from contextlib import contextmanager


def _get_secrets():
    """Lire les secrets Streamlit sans exposer leurs valeurs."""
    try:
        import streamlit as st
        return st.secrets
    except Exception:
        return {}


def get_database_target() -> str:
    """Conserver l'API interne historique : la cible est toujours locale."""
    return "local"


def _get_database_target() -> str:
    """Alias rétrocompatible."""
    return get_database_target()


def connect_postgres():
    """Ouvrir une connexion vers l'unique PostgreSQL local configuré."""
    try:
        import psycopg
    except ImportError as error:
        raise RuntimeError(
            "Dépendance manquante : installe psycopg avec "
            "'pip install \"psycopg[binary]>=3.2,<4\"'."
        ) from error

    database = _get_secrets().get("database", {})
    local = database.get("local", {})
    required = ("host", "port", "dbname", "user", "password")
    missing = [key for key in required if not local.get(key)]

    if missing:
        raise RuntimeError(
            "Configuration PostgreSQL locale incomplète. "
            "Paramètres manquants dans [database.local] : "
            + ", ".join(missing)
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


@contextmanager
def postgres_connection():
    """Fournir une connexion et toujours la fermer."""
    connection = connect_postgres()
    try:
        yield connection
    finally:
        connection.close()


def check_database():
    """Contrôler les volumes et tables essentiels en lecture seule."""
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
            "Schéma PostgreSQL local incomplet. Tables trouvées : "
            + ", ".join(tables)
        )

    return {
        "teams": counts[0],
        "matches": counts[1],
        "predictions": counts[2],
        "tables": tables,
    }
