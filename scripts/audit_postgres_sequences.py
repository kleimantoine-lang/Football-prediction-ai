"""Audit en lecture seule des séquences IDENTITY PostgreSQL.

Vérifie que le prochain identifiant généré ne risque pas de collisionner
avec les identifiants déjà présents dans les tables métier principales.
Aucune séquence n'est avancée ou réinitialisée par ce script.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR))

from psycopg import sql

from src.database.postgres import postgres_connection

TABLES = ("teams", "matches", "prediction_history")


def inspect_table(cursor, table: str) -> bool:
    """Afficher l'état d'une séquence et retourner True si elle est sûre."""
    cursor.execute(
        "SELECT pg_get_serial_sequence(%s, 'id')",
        (f"public.{table}",),
    )
    sequence_name = cursor.fetchone()[0]

    if not sequence_name:
        print(f"[ERREUR] {table}: aucune séquence associée à id.")
        return False

    # pg_get_serial_sequence renvoie un nom qualifié par PostgreSQL.
    if "." not in sequence_name:
        print(f"[ERREUR] {table}: nom de séquence inattendu: {sequence_name}")
        return False

    schema_name, relation_name = sequence_name.split(".", 1)
    relation_name = relation_name.strip('"')
    schema_name = schema_name.strip('"')

    cursor.execute(
        sql.SQL("SELECT last_value, is_called FROM {}.{}").format(
            sql.Identifier(schema_name),
            sql.Identifier(relation_name),
        )
    )
    last_value, is_called = cursor.fetchone()

    cursor.execute(
        """
        SELECT increment_by
        FROM pg_sequences
        WHERE schemaname = %s AND sequencename = %s
        """,
        (schema_name, relation_name),
    )
    sequence_metadata = cursor.fetchone()
    if not sequence_metadata or sequence_metadata[0] <= 0:
        print(f"[ERREUR] {table}: incrément de séquence absent ou non positif.")
        return False

    increment = sequence_metadata[0]
    next_value = last_value + increment if is_called else last_value

    cursor.execute(
        sql.SQL("SELECT MAX(id), COUNT(*) FROM {}.{}").format(
            sql.Identifier("public"),
            sql.Identifier(table),
        )
    )
    max_id, row_count = cursor.fetchone()

    print(f"\n{table}")
    print(f"  Lignes : {row_count}")
    print(f"  Séquence : {sequence_name}")
    print(f"  Dernière valeur réservée : {last_value}")
    print(f"  nextval() attendu : {next_value}")
    print(f"  ID maximum en table : {max_id}")

    if max_id is not None and next_value <= max_id:
        print("  [ALERTE] La séquence risque de générer un ID déjà utilisé.")
        return False

    print("  [OK] Aucun conflit de séquence détecté.")
    return True


def main() -> int:
    print("=" * 68)
    print("AUDIT DES SÉQUENCES POSTGRESQL — LECTURE SEULE")
    print("=" * 68)

    with postgres_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION READ ONLY")
            results = [inspect_table(cursor, table) for table in TABLES]

    print("\n" + "=" * 68)
    if all(results):
        print("[OK] Toutes les séquences contrôlées sont cohérentes.")
        print("Aucune donnée ni séquence n'a été modifiée.")
        return 0

    print("[ALERTE] Au moins une séquence nécessite une vérification.")
    print("Aucune correction automatique n'a été effectuée.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
