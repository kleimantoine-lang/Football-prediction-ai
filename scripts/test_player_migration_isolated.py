from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import psycopg
from psycopg import sql

from src.database.postgres import postgres_connection, get_database_target

DB_NAME = "football_player_migration_test"
MIGRATION = Path("migrations/20261211_01_player_module.sql")

created = False
test_conn = None

def check(condition, message):
    if not condition:
        raise AssertionError(message)
    print("OK -", message)

try:
    if get_database_target() != "local":
        raise RuntimeError("Sécurité : DATABASE_TARGET doit être 'local'.")

    if not MIGRATION.exists():
        raise FileNotFoundError(f"Migration introuvable : {MIGRATION}")

    migration_sql = MIGRATION.read_text(encoding="utf-8")

    with postgres_connection() as admin:
        admin.autocommit = True

        with admin.cursor() as cur:
            cur.execute(
                "SELECT 1 FROM pg_database WHERE datname = %s",
                (DB_NAME,)
            )
            if cur.fetchone():
                raise RuntimeError(
                    f"La base {DB_NAME} existe déjà. "
                    "Par sécurité, elle ne sera pas touchée."
                )

            cur.execute(
                sql.SQL("CREATE DATABASE {}").format(
                    sql.Identifier(DB_NAME)
                )
            )
            created = True

        print(f"Base temporaire créée : {DB_NAME}")

        try:
            test_conn = psycopg.connect(
                host=admin.info.host,
                port=admin.info.port,
                user=admin.info.user,
                password=admin.info.password,
                dbname=DB_NAME,
                connect_timeout=10,
                autocommit=True,
            )

            with test_conn.cursor() as cur:
                # Schéma minimal reproduisant les types réels des deux IDs.
                cur.execute("""
                    CREATE TABLE public.teams (
                        id BIGINT PRIMARY KEY
                    );
                    CREATE TABLE public.matches (
                        id BIGINT PRIMARY KEY
                    );
                    INSERT INTO public.teams (id) VALUES (1), (2);
                    INSERT INTO public.matches (id) VALUES (100);
                """)

                # Exécution de la migration réelle.
                cur.execute(migration_sql)

                expected = {
                    "player_match_stats",
                    "player_predictions",
                    "player_prediction_odds",
                    "player_prediction_results",
                    "player_model_runs",
                }

                cur.execute("""
                    SELECT table_name
                    FROM information_schema.tables
                    WHERE table_schema = 'public'
                      AND table_type = 'BASE TABLE'
                    ORDER BY table_name
                """)
                tables = {row[0] for row in cur.fetchall()}

                check(expected.issubset(tables),
                      "Les cinq tables joueurs sont créées.")

                # Vérification des clés étrangères.
                cur.execute("""
                    SELECT COUNT(*)
                    FROM pg_constraint c
                    JOIN pg_class t ON t.oid = c.conrelid
                    WHERE t.relnamespace = 'public'::regnamespace
                      AND c.contype = 'f'
                      AND t.relname IN (
                        'player_match_stats',
                        'player_predictions',
                        'player_prediction_odds',
                        'player_prediction_results'
                      )
                """)
                fk_count = cur.fetchone()[0]
                check(fk_count >= 5, "Les clés étrangères sont présentes.")

                # Insertion valide : les NULL restent bien des NULL.
                cur.execute("""
                    INSERT INTO public.player_match_stats (
                        match_id, team_id, provider_fixture_id,
                        provider_player_id, player_name, goals, assists
                    )
                    VALUES (100, 1, 900001, 700001, 'Test Player', NULL, 0)
                    RETURNING goals, assists
                """)
                goals, assists = cur.fetchone()
                check(goals is None and assists == 0,
                      "Les NULL et les zéros sont conservés.")

                # Vérification de l'unicité d'import.
                cur.execute("""
                    SELECT COUNT(*)
                    FROM public.player_match_stats
                    WHERE provider_fixture_id = 900001
                      AND provider_player_id = 700001
                """)
                check(cur.fetchone()[0] == 1,
                      "L'identité d'import est enregistrée.")

                # Vérification du contrôle des bookmakers.
                try:
                    cur.execute("""
                        INSERT INTO public.player_predictions (
                            match_id, provider_fixture_id,
                            provider_player_id, player_name, market,
                            threshold, probability, fair_odds,
                            model_name, model_version
                        )
                        VALUES (
                            100, 900002, 700002, 'Test Player',
                            'goals', 1, 0.5, 2.0, 'test', '1'
                        )
                        RETURNING id
                    """)
                    prediction_id = cur.fetchone()[0]

                    cur.execute("""
                        INSERT INTO public.player_prediction_odds (
                            prediction_id, bookmaker, odds
                        )
                        VALUES (%s, 'bookmaker_invalide', 2.5)
                    """, (prediction_id,))
                    raise AssertionError(
                        "Un bookmaker non autorisé a été accepté."
                    )
                except psycopg.errors.CheckViolation:
                    print("OK - Les bookmakers non autorisés sont refusés.")

                # Vérification d'une contrainte de probabilité.
                try:
                    cur.execute("""
                        INSERT INTO public.player_predictions (
                            match_id, provider_fixture_id,
                            provider_player_id, player_name, market,
                            threshold, probability, fair_odds,
                            model_name, model_version
                        )
                        VALUES (
                            100, 900003, 700003, 'Test Player',
                            'goals', 1, 1.5, 2.0, 'test', '1'
                        )
                    """)
                    raise AssertionError(
                        "Une probabilité supérieure à 1 a été acceptée."
                    )
                except psycopg.errors.CheckViolation:
                    print("OK - Les probabilités invalides sont refusées.")

            # Vérification de la réexécution idempotente.
            test_conn.execute(migration_sql)
            print("OK - La migration peut être rejouée.")

        finally:
            if test_conn is not None:
                test_conn.close()
                test_conn = None

            # Suppression exclusivement de la base créée par ce script.
            if created:
                with admin.cursor() as cur:
                    cur.execute(
                        sql.SQL("DROP DATABASE {} WITH (FORCE)").format(
                            sql.Identifier(DB_NAME)
                        )
                    )
                created = False
                print(f"Base temporaire supprimée : {DB_NAME}")

    print("\nTOUS LES TESTS SONT PASSÉS.")

except Exception as exc:
    print("\nÉCHEC DU TEST :", repr(exc))
    raise
