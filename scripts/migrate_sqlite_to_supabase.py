"""One-time, idempotent migration from the local SQLite DB to Supabase.

Run from the repository root:
    python scripts/migrate_sqlite_to_supabase.py

The Supabase secret/service-role key is requested privately in the terminal and
is never written to disk or printed.
"""
from __future__ import annotations

import getpass
import json
import os
import sqlite3
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

DB_PATH = Path("data/database/football.db")
TABLES = {
    "teams": ("id", "name", "country"),
    "matches": (
        "id", "competition", "match_date", "home_team_id", "away_team_id",
        "home_goals", "away_goals", "status",
    ),
    "prediction_history": (
        "id", "match_id", "created_at", "competition", "home_team",
        "away_team", "as_of_date", "lambda_home", "lambda_away",
        "raw_probabilities_json", "calibrated_probabilities_json",
        "bookmaker_odds_json", "actual_home_goals", "actual_away_goals",
        "outcomes_json", "profit_units_json", "settled_at",
    ),
}
BATCH_SIZE = 500


def request_json(url: str, api_key: str, method: str = "GET",
                 payload: Any = None, extra_headers: dict[str, str] | None = None):
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {
        "apikey": api_key,
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    if extra_headers:
        headers.update(extra_headers)
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=90) as response:
            raw = response.read()
            return response.status, response.headers, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as exc:
        details = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Supabase HTTP {exc.code}: {details}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Connexion Supabase impossible: {exc.reason}") from exc


def remote_count(base_url: str, api_key: str, table: str) -> int:
    url = f"{base_url}/rest/v1/{table}?select=id"
    _, headers, _ = request_json(
        url, api_key, extra_headers={"Range": "0-0", "Prefer": "count=exact"}
    )
    content_range = headers.get("Content-Range", "*/0")
    return int(content_range.rsplit("/", 1)[-1])


def main() -> int:
    if not DB_PATH.exists():
        print(f"Base SQLite introuvable: {DB_PATH}")
        return 1

    base_url = input("Supabase Project URL (https://....supabase.co): ").strip().rstrip("/")
    if not base_url.startswith("https://") or ".supabase.co" not in base_url:
        print("URL Supabase invalide.")
        return 1

    api_key = getpass.getpass("Supabase secret/service-role key (saisie masquée): ").strip()
    if not api_key:
        print("Clé absente.")
        return 1

    try:
        print("\nConnexion et vérification des tables distantes...")
        before = {table: remote_count(base_url, api_key, table) for table in TABLES}
        print("Lignes déjà présentes dans Supabase:", before)
        print("La migration utilise un upsert sur id: elle peut être relancée sans dupliquer les lignes.")

        with sqlite3.connect(DB_PATH) as connection:
            connection.row_factory = sqlite3.Row
            source_counts = {}
            for table, columns in TABLES.items():
                actual = {
                    row["name"]
                    for row in connection.execute(f"PRAGMA table_info({table})")
                }
                missing = set(columns) - actual
                if missing:
                    raise RuntimeError(f"Colonnes absentes dans SQLite ({table}): {sorted(missing)}")
                rows = connection.execute(
                    f"SELECT {', '.join(columns)} FROM {table} ORDER BY id"
                ).fetchall()
                source_counts[table] = len(rows)
                print(f"\n{table}: {len(rows)} lignes à transférer")
                for start in range(0, len(rows), BATCH_SIZE):
                    batch = [dict(row) for row in rows[start:start + BATCH_SIZE]]
                    query = urllib.parse.urlencode({"on_conflict": "id"})
                    url = f"{base_url}/rest/v1/{table}?{query}"
                    request_json(
                        url,
                        api_key,
                        method="POST",
                        payload=batch,
                        extra_headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
                    )
                    done = min(start + len(batch), len(rows))
                    print(f"  {done}/{len(rows)}")

        print("\nVérification des nombres de lignes dans Supabase...")
        after = {table: remote_count(base_url, api_key, table) for table in TABLES}
        print("\nBilan SQLite:", source_counts)
        print("Bilan Supabase:", after)

        mismatches = {
            table: (source_counts[table], after[table])
            for table in TABLES
            if source_counts[table] != after[table]
        }
        if mismatches:
            print("\nATTENTION: les nombres ne correspondent pas:", mismatches)
            print("Ne supprime pas la base SQLite. Envoie ce bilan pour diagnostic.")
            return 2

        print("\nMigration vérifiée: les nombres de lignes correspondent.")
        print("Étape restante: synchroniser les séquences PostgreSQL avant les prochains inserts.")
        print("Ne supprime pas la sauvegarde SQLite.")
        return 0
    except Exception as exc:
        print(f"\nÉCHEC DE MIGRATION: {exc}")
        print("La base SQLite locale n'a pas été modifiée. Corrige l'erreur puis relance le script.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
