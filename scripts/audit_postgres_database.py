"""Read-only inventory and integrity overview for the local PostgreSQL database.

This script does not create, alter, insert, update or delete anything.
It sets the current transaction to READ ONLY before inspecting the schema.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR))

from psycopg import sql

from src.database.postgres import postgres_connection

CORE_TABLES = {"teams", "matches", "prediction_history"}


def main() -> int:
    with postgres_connection() as connection:
        with connection.cursor() as cursor:
            # PostgreSQL itself enforces that this session cannot write.
            cursor.execute("SET TRANSACTION READ ONLY")

            cursor.execute(
                """
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = 'public'
                  AND table_type = 'BASE TABLE'
                ORDER BY table_name
                """
            )
            tables = [row[0] for row in cursor.fetchall()]
            table_names = set(tables)

            print("=" * 72)
            print("AUDIT POSTGRESQL — INVENTAIRE EN LECTURE SEULE")
            print("=" * 72)
            print("Base : connexion locale configurée dans .streamlit/secrets.toml")
            print("Écriture autorisée : NON")
            print()

            missing_core = sorted(CORE_TABLES - table_names)
            if missing_core:
                print("[ERREUR] Tables métier essentielles absentes :")
                for name in missing_core:
                    print(f"  - {name}")
            else:
                print("[OK] Tables métier essentielles présentes.")

            print("\n=== VOLUMES EXACTS ===")
            for table in tables:
                cursor.execute(
                    sql.SQL("SELECT COUNT(*) FROM {}.{}").format(
                        sql.Identifier("public"),
                        sql.Identifier(table),
                    )
                )
                count = cursor.fetchone()[0]
                print(f"{table}: {count:,} lignes".replace(",", " "))

            print("\n=== COLONNES ET TYPES ===")
            cursor.execute(
                """
                SELECT table_name, column_name, data_type,
                       udt_name, is_nullable, column_default,
                       is_identity, identity_generation
                FROM information_schema.columns
                WHERE table_schema = 'public'
                ORDER BY table_name, ordinal_position
                """
            )
            for row in cursor.fetchall():
                table, column, data_type, udt, nullable, default, identity, generation = row
                type_label = data_type if data_type != "USER-DEFINED" else udt
                null_label = "NULL" if nullable == "YES" else "NOT NULL"
                identity_label = (
                    f" IDENTITY {generation}" if identity == "YES" else ""
                )
                default_label = f" DEFAULT {default}" if default else ""
                print(
                    f"{table}.{column}: {type_label} {null_label}"
                    f"{identity_label}{default_label}"
                )

            print("\n=== CONTRAINTES ===")
            cursor.execute(
                """
                SELECT rel.relname, con.conname, con.contype,
                       con.convalidated, pg_get_constraintdef(con.oid)
                FROM pg_constraint AS con
                JOIN pg_class AS rel ON rel.oid = con.conrelid
                JOIN pg_namespace AS ns ON ns.oid = rel.relnamespace
                WHERE ns.nspname = 'public'
                ORDER BY rel.relname, con.contype, con.conname
                """
            )
            constraints = cursor.fetchall()
            if not constraints:
                print("Aucune contrainte trouvée.")
            for table, name, kind, validated, definition in constraints:
                kind_label = {
                    "p": "PRIMARY KEY",
                    "u": "UNIQUE",
                    "f": "FOREIGN KEY",
                    "c": "CHECK",
                    "x": "EXCLUSION",
                }.get(kind, kind)
                state = "VALIDÉE" if validated else "NON VALIDÉE"
                print(f"{table}.{name} [{kind_label}] [{state}] {definition}")

            print("\n=== INDEX ===")
            cursor.execute(
                """
                SELECT tablename, indexname, indexdef
                FROM pg_indexes
                WHERE schemaname = 'public'
                ORDER BY tablename, indexname
                """
            )
            indexes = cursor.fetchall()
            if not indexes:
                print("Aucun index trouvé.")
            for table, name, definition in indexes:
                print(f"{table}.{name}: {definition}")

            print("\n=== BILAN ===")
            print(f"Tables publiques : {len(tables)}")
            print(f"Contraintes : {len(constraints)}")
            print(f"Index : {len(indexes)}")
            if missing_core:
                print("Résultat : INCOMPLET — vérifier le schéma.")
                return 1
            print("Résultat : inventaire terminé. Aucune donnée modifiée.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
