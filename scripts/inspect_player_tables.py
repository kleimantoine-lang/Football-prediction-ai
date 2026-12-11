import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.database.postgres import (
    postgres_connection,
    get_database_target,
)

print("Cible active :", get_database_target())

if get_database_target() != "local":
    raise SystemExit(
        "ARRÊT : la base active n'est pas PostgreSQL local."
    )

with postgres_connection() as conn:
    with conn.cursor() as cur:
        cur.execute("""
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = 'public'
              AND table_type = 'BASE TABLE'
            ORDER BY table_name
        """)

        tables = [row[0] for row in cur.fetchall()]

        print("\n========== TABLES ==========")
        for table in tables:
            print("\nTABLE :", table)

            cur.execute("""
                SELECT column_name, data_type, is_nullable,
                       column_default
                FROM information_schema.columns
                WHERE table_schema = 'public'
                  AND table_name = %s
                ORDER BY ordinal_position
            """, (table,))

            for column in cur.fetchall():
                print(" ", column)

            cur.execute("""
                SELECT indexname, indexdef
                FROM pg_indexes
                WHERE schemaname = 'public'
                  AND tablename = %s
                ORDER BY indexname
            """, (table,))

            print(" INDEX :")
            for index in cur.fetchall():
                print(" ", index[0], ":", index[1])

        cur.execute("""
            SELECT
                tc.table_name,
                kcu.column_name,
                ccu.table_name AS foreign_table,
                ccu.column_name AS foreign_column
            FROM information_schema.table_constraints tc
            JOIN information_schema.key_column_usage kcu
              ON tc.constraint_name = kcu.constraint_name
             AND tc.constraint_schema = kcu.constraint_schema
            JOIN information_schema.constraint_column_usage ccu
              ON ccu.constraint_name = tc.constraint_name
             AND ccu.constraint_schema = tc.constraint_schema
            WHERE tc.constraint_type = 'FOREIGN KEY'
              AND tc.table_schema = 'public'
            ORDER BY tc.table_name, kcu.column_name
        """)

        print("\n========== CLÉS ÉTRANGÈRES ==========")
        for row in cur.fetchall():
            print(row)

print("\nDiagnostic terminé : aucune donnée modifiée.")
