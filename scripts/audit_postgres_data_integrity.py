"""Audit métier PostgreSQL en lecture seule (équipes, matchs, prédictions).

Ne modifie aucune donnée. Les contrôles sont conditionnés à la présence
des tables/colonnes afin de rester compatible avec le schéma réellement installé.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR))

from psycopg import sql

from src.database.postgres import postgres_connection


def get_columns(cursor, table: str) -> set[str]:
    cursor.execute(
        """
        SELECT column_name
        FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = %s
        """,
        (table,),
    )
    return {row[0] for row in cursor.fetchall()}


def table_exists(cursor, table: str) -> bool:
    cursor.execute("SELECT to_regclass(%s)", (f"public.{table}",))
    return cursor.fetchone()[0] is not None


def report_duplicate_groups(cursor, table: str, columns: tuple[str, ...], label: str) -> int:
    available = get_columns(cursor, table)
    if not set(columns).issubset(available):
        print(f"[IGNORÉ] {label}: colonnes absentes.")
        return 0

    group_columns = sql.SQL(", ").join(sql.Identifier(column) for column in columns)
    query = sql.SQL(
        "SELECT COUNT(*) FROM ("
        " SELECT 1 FROM public.{} GROUP BY {} HAVING COUNT(*) > 1"
        ") AS duplicate_groups"
    ).format(sql.Identifier(table), group_columns)
    cursor.execute(query)
    count = cursor.fetchone()[0]
    print(f"{label}: {count} groupe(s) en doublon.")
    if count:
        sample_query = sql.SQL(
            "SELECT {}, COUNT(*) AS occurrences FROM public.{} "
            "GROUP BY {} HAVING COUNT(*) > 1 ORDER BY occurrences DESC LIMIT 10"
        ).format(group_columns, sql.Identifier(table), group_columns)
        cursor.execute(sample_query)
        for row in cursor.fetchall():
            print(f"  - {row}")
    return count


def report_negative_values(cursor, table: str, columns: tuple[str, ...], label: str) -> int:
    available = get_columns(cursor, table)
    existing = [column for column in columns if column in available]
    if not existing:
        print(f"[IGNORÉ] {label}: colonnes absentes.")
        return 0

    conditions = sql.SQL(" OR ").join(
        sql.SQL("{} < 0").format(sql.Identifier(column)) for column in existing
    )
    query = sql.SQL("SELECT COUNT(*) FROM public.{} WHERE {}").format(
        sql.Identifier(table), conditions
    )
    cursor.execute(query)
    count = cursor.fetchone()[0]
    print(f"{label}: {count} ligne(s) avec valeur négative.")
    return count


def audit_single_column_foreign_keys(cursor) -> tuple[int, int]:
    """Contrôler les FK simples ; signaler explicitement les FK composites ignorées."""
    cursor.execute(
        """
        SELECT
            k.table_name,
            k.column_name,
            c.table_name AS foreign_table,
            c.column_name AS foreign_column,
            k.constraint_name,
            COUNT(*) OVER (PARTITION BY k.constraint_name, k.table_name) AS key_size
        FROM information_schema.key_column_usage AS k
        JOIN information_schema.constraint_column_usage AS c
          ON c.constraint_catalog = k.constraint_catalog
         AND c.constraint_schema = k.constraint_schema
         AND c.constraint_name = k.constraint_name
        WHERE k.constraint_schema = 'public'
          AND k.table_schema = 'public'
          AND k.position_in_unique_constraint IS NOT NULL
        ORDER BY k.table_name, k.constraint_name, k.ordinal_position
        """
    )
    rows = cursor.fetchall()
    checked = 0
    orphan_total = 0
    seen_composite: set[tuple[str, str]] = set()

    for table, column, foreign_table, foreign_column, constraint, key_size in rows:
        key = (table, constraint)
        if key_size != 1:
            if key not in seen_composite:
                print(
                    f"[INFO] FK composite ignorée par le contrôle automatique : "
                    f"{table}.{constraint}"
                )
                seen_composite.add(key)
            continue

        query = sql.SQL(
            "SELECT COUNT(*) FROM public.{} AS child "
            "LEFT JOIN public.{} AS parent "
            "ON child.{} = parent.{} "
            "WHERE child.{} IS NOT NULL AND parent.{} IS NULL"
        ).format(
            sql.Identifier(table),
            sql.Identifier(foreign_table),
            sql.Identifier(column),
            sql.Identifier(foreign_column),
            sql.Identifier(column),
            sql.Identifier(foreign_column),
        )
        cursor.execute(query)
        orphan_count = cursor.fetchone()[0]
        checked += 1
        orphan_total += orphan_count
        status = "OK" if orphan_count == 0 else "ALERTE"
        print(
            f"[{status}] FK {table}.{column} -> "
            f"{foreign_table}.{foreign_column}: {orphan_count} orphelin(s)."
        )

    if checked == 0:
        print("Aucune FK simple à contrôler.")
    return checked, orphan_total


def main() -> int:
    issues = 0
    print("=" * 72)
    print("AUDIT D'INTÉGRITÉ MÉTIER POSTGRESQL — LECTURE SEULE")
    print("=" * 72)

    with postgres_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION READ ONLY")

            print("\n=== TABLES PRINCIPALES ===")
            for table in ("teams", "matches", "prediction_history"):
                if not table_exists(cursor, table):
                    print(f"[ERREUR] Table absente : public.{table}")
                    issues += 1
                    continue
                cursor.execute(
                    sql.SQL("SELECT COUNT(*) FROM public.{}").format(
                        sql.Identifier(table)
                    )
                )
                print(f"{table}: {cursor.fetchone()[0]} lignes")

            print("\n=== DOUBLONS MÉTIER ===")
            if table_exists(cursor, "teams"):
                issues += report_duplicate_groups(
                    cursor, "teams", ("name", "country"),
                    "Équipes avec même nom et pays",
                )
            if table_exists(cursor, "matches"):
                issues += report_duplicate_groups(
                    cursor,
                    "matches",
                    ("competition", "match_date", "home_team_id", "away_team_id"),
                    "Matchs avec même compétition/date/équipes",
                )

            print("\n=== COHÉRENCE DES SCORES ===")
            if table_exists(cursor, "matches"):
                issues += report_negative_values(
                    cursor, "matches", ("home_goals", "away_goals"),
                    "Scores négatifs",
                )
                match_columns = get_columns(cursor, "matches")
                if {"home_team_id", "away_team_id"}.issubset(match_columns):
                    cursor.execute(
                        """
                        SELECT COUNT(*)
                        FROM public.matches
                        WHERE home_team_id IS NOT NULL
                          AND home_team_id = away_team_id
                        """
                    )
                    same_team = cursor.fetchone()[0]
                    print(f"Matchs avec la même équipe à domicile et extérieur: {same_team}")
                    issues += same_team

            print("\n=== INTÉGRITÉ DES CLÉS ÉTRANGÈRES ===")
            checked, orphan_count = audit_single_column_foreign_keys(cursor)
            issues += orphan_count

            print("\n=== BILAN ===")
            print(f"Clés étrangères simples contrôlées : {checked}")
            if issues:
                print(f"[ALERTE] {issues} anomalie(s) détectée(s).")
                print("Aucune correction automatique effectuée.")
                return 1
            print("[OK] Aucun problème détecté par les contrôles exécutés.")
            print("Aucune donnée modifiée.")
            return 0


if __name__ == "__main__":
    raise SystemExit(main())
