
"""Diagnostic PostgreSQL en lecture seule."""
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR))

from src.database.postgres import postgres_connection

TABLES = ("teams", "matches", "prediction_history")


def main():
    with postgres_connection() as connection:
        with connection.cursor() as cursor:
            print("\n=== VERSION POSTGRESQL ===")
            cursor.execute("SELECT version()")
            print(cursor.fetchone()[0])

            print("\n=== GENERATION AUTOMATIQUE DES ID ===")
            for table in TABLES:
                cursor.execute(
                    """
                    SELECT column_name, is_identity,
                           identity_generation, column_default
                    FROM information_schema.columns
                    WHERE table_schema = 'public'
                      AND table_name = %s
                      AND column_name = 'id'
                    """,
                    (table,),
                )
                row = cursor.fetchone()

                if row:
                    print(
                        f"{table}: identity={row[1]}, "
                        f"generation={row[2]}, default={row[3]}"
                    )

                cursor.execute(
                    "SELECT pg_get_serial_sequence(%s, 'id')",
                    (f"public.{table}",),
                )
                print("Séquence associée :", cursor.fetchone()[0])

            print("\n=== VOLUMES ===")
            for table in TABLES:
                cursor.execute(f'SELECT COUNT(*) FROM public."{table}"')
                print(f"{table}: {cursor.fetchone()[0]} lignes")

    print("\nDiagnostic terminé. Aucune donnée modifiée.")


if __name__ == "__main__":
    main()
