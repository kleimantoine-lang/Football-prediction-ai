"""Audit local, en lecture seule, des NULL de player_match_stats.

Aucun appel réseau/API. Aucune écriture SQL. L'audit classe les NULL selon les
preuves déjà présentes dans PostgreSQL et les métadonnées JSONB conservées.
Il n'infère jamais zéro à partir d'une simple absence de but/événement.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

STAT_FIELDS = (
    "minutes", "goals", "assists", "total_shots", "shots_on_target",
    "key_passes", "total_passes", "tackles",
)
EVENT_TABLE_CANDIDATES = ("player_match_events", "match_events", "events")


def classify_status(raw_values: Any, field_status: Any, field: str, db_value: Any) -> str:
    """Compare persisted column with source metadata without inventing a value."""
    raw_values = raw_values if isinstance(raw_values, dict) else {}
    field_status = field_status if isinstance(field_status, dict) else {}
    status = field_status.get(field)
    raw = raw_values.get(field)

    if status == "zero":
        return "zero_consistent" if db_value == 0 and raw in (0, "0") else "metadata_conflict_zero"
    if status == "value":
        return "value_consistent" if db_value is not None and db_value > 0 else "metadata_conflict_value"
    if status == "null":
        return "null_unresolved" if db_value is None and raw is None else "metadata_conflict_null"
    if status == "missing":
        return "missing_unresolved" if db_value is None else "metadata_conflict_missing"
    if db_value is None:
        return "null_without_status"
    return "value_without_status"


MINUTE_BUCKET_ORDER = ("played_minutes_gt_0", "no_minutes", "minutes_unknown")


def minute_bucket_for(minutes: Any) -> str:
    if minutes is None:
        return "minutes_unknown"
    if minutes == 0:
        return "no_minutes"
    return "played_minutes_gt_0"


def select_balanced_samples(
    candidates: dict[str, dict[str, list[dict[str, Any]]]],
    limit: int,
) -> list[dict[str, Any]]:
    """Return at most limit samples per field, balanced across minute buckets."""
    selected: list[dict[str, Any]] = []
    for field in STAT_FIELDS:
        buckets = candidates.get(field, {})
        bucket_names = list(MINUTE_BUCKET_ORDER)
        bucket_names.extend(sorted(set(buckets) - set(MINUTE_BUCKET_ORDER)))
        offsets = {bucket: 0 for bucket in bucket_names}
        field_samples: list[dict[str, Any]] = []

        while len(field_samples) < limit:
            added = False
            for bucket in bucket_names:
                rows = buckets.get(bucket, [])
                offset = offsets[bucket]
                if offset < len(rows) and len(field_samples) < limit:
                    field_samples.append(rows[offset])
                    offsets[bucket] += 1
                    added = True
            if not added:
                break
        selected.extend(field_samples)
    return selected


def table_columns(cursor, table: str) -> set[str]:
    cursor.execute(
        """SELECT column_name FROM information_schema.columns
           WHERE table_schema='public' AND table_name=%s""",
        (table,),
    )
    return {row[0] for row in cursor.fetchall()}


def table_exists(cursor, table: str) -> bool:
    cursor.execute("SELECT to_regclass(%s)", (f"public.{table}",))
    return cursor.fetchone()[0] is not None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "reports" / "player_null_evidence")
    parser.add_argument(
        "--sample-limit", type=int, default=20,
        help="Nombre maximal d’exemples par statistique (répartis entre les catégories de minutes).",
    )
    args = parser.parse_args()
    if args.sample_limit < 1 or args.sample_limit > 1000:
        parser.error("--sample-limit doit être compris entre 1 et 1000.")

    os.environ["DATABASE_TARGET"] = "local"
    from src.database.postgres import get_database_target, postgres_connection

    if get_database_target() != "local":
        raise RuntimeError("ARRÊT : la cible active n'est pas PostgreSQL local.")

    args.out.mkdir(parents=True, exist_ok=True)
    summary: dict[str, Any] = {
        "mode": "READ ONLY",
        "database_target": "local",
        "api_calls": 0,
        "writes": 0,
        "warnings": [],
        "fields": {},
        "evidence_limits": [],
    }
    sample_candidates: dict[str, dict[str, list[dict[str, Any]]]] = {}

    with postgres_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION READ ONLY")
            cursor.execute("SELECT current_database(), current_user")
            db_name, db_user = cursor.fetchone()
            summary["database"] = db_name
            summary["database_user"] = db_user

            if not table_exists(cursor, "player_match_stats"):
                summary["status"] = "PLAYER_TABLE_ABSENT"
                summary["warnings"].append(
                    "public.player_match_stats n'existe pas dans cette base locale. "
                    "Aucune migration n'a été exécutée."
                )
            else:
                columns = table_columns(cursor, "player_match_stats")
                required = {
                    "id", "match_id", "player_name", "minutes", "raw_values",
                    "field_status", "position",
                }
                missing = sorted(required - columns)
                if missing:
                    summary["status"] = "SCHEMA_INCOMPLETE"
                    summary["warnings"].append(
                        "Colonnes nécessaires absentes : " + ", ".join(missing)
                    )
                else:
                    selected = [
                        "id", "match_id", "player_name", "position", "minutes",
                        "raw_values", "field_status",
                    ]
                    selected.extend(field for field in STAT_FIELDS if field in columns)
                    projection = ", ".join('"' + c + '"' for c in selected)
                    cursor.execute(f"SELECT {projection} FROM public.player_match_stats ORDER BY id")
                    rows = cursor.fetchall()
                    indexes = {name: index for index, name in enumerate(selected)}
                    summary["total_observations"] = len(rows)

                    for field in STAT_FIELDS:
                        if field not in indexes:
                            summary["fields"][field] = {"status": "COLUMN_ABSENT"}
                            continue
                        states: Counter[str] = Counter()
                        null_by_minutes: Counter[str] = Counter()
                        null_by_position: Counter[str] = Counter()
                        null_count = 0
                        for row in rows:
                            value = row[indexes[field]]
                            raw_values = row[indexes["raw_values"]]
                            field_status = row[indexes["field_status"]]
                            state = classify_status(raw_values, field_status, field, value)
                            states[state] += 1
                            if value is None:
                                null_count += 1
                                minutes = row[indexes["minutes"]]
                                minute_bucket = minute_bucket_for(minutes)
                                null_by_minutes[minute_bucket] += 1
                                position = str(row[indexes["position"]] or "UNKNOWN").upper()
                                null_by_position[position] += 1
                                minute_bucket = minute_bucket_for(minutes)
                                field_buckets = sample_candidates.setdefault(field, {})
                                bucket_samples = field_buckets.setdefault(minute_bucket, [])
                                # Keep a bounded candidate pool per field and minute
                                # bucket, then balance the final per-field sample below.
                                if len(bucket_samples) < args.sample_limit:
                                    bucket_samples.append({
                                        "id": row[indexes["id"]],
                                        "match_id": row[indexes["match_id"]],
                                        "player_name": row[indexes["player_name"]],
                                        "position": position,
                                        "minutes": minutes,
                                        "minute_bucket": minute_bucket,
                                        "field": field,
                                        "state": state,
                                        "raw_values": raw_values if isinstance(raw_values, dict) else {},
                                        "field_status": field_status if isinstance(field_status, dict) else {},
                                    })
                        summary["fields"][field] = {
                            "null_count": null_count,
                            "non_null_count": len(rows) - null_count,
                            "metadata_states": dict(states),
                            "null_by_minutes": dict(null_by_minutes),
                            "null_by_position": dict(null_by_position),
                        }

                    # Inspect existing event-like tables only; never use them as a
                    # blanket proof that a player without an event recorded zero.
                    event_tables = []
                    for table in EVENT_TABLE_CANDIDATES:
                        if table_exists(cursor, table):
                            event_tables.append({"table": table, "columns": sorted(table_columns(cursor, table))})
                    summary["event_tables_found"] = event_tables
                    if not event_tables:
                        summary["evidence_limits"].append(
                            "Aucune table d'événements joueurs générique détectée. "
                            "Un zéro ne peut donc pas être déduit de l'absence d'événement."
                        )
                    summary["evidence_limits"].append(
                        "Un statut 'null' ou 'missing' n'est jamais converti en zéro par cet audit."
                    )
                    summary["status"] = "OK_READ_ONLY"

    samples = select_balanced_samples(sample_candidates, args.sample_limit)
    sample_counts: dict[str, dict[str, int]] = {}
    for sample in samples:
        field_counts = sample_counts.setdefault(sample["field"], {})
        bucket = sample["minute_bucket"]
        field_counts[bucket] = field_counts.get(bucket, 0) + 1
    summary["sample_limit_per_field"] = args.sample_limit
    summary["sample_counts"] = sample_counts

    summary_path = args.out / "summary.json"
    samples_path = args.out / "null_samples.json"
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    samples_path.write_text(json.dumps(samples, ensure_ascii=False, indent=2), encoding="utf-8")

    print("=" * 72)
    print("AUDIT DES NULL JOUEURS — PREUVES INTERNES UNIQUEMENT")
    print("=" * 72)
    print(f"Base : {summary.get('database', 'non déterminée')}")
    print(f"Cible : {summary['database_target']} | Transaction : READ ONLY")
    print(f"Appels API : {summary['api_calls']} | Écritures : {summary['writes']}")
    if "total_observations" in summary:
        print(f"Observations : {summary['total_observations']}")
        for field, info in summary["fields"].items():
            if "null_count" not in info:
                print(f"{field}: {info['status']}")
                continue
            print(f"\n{field}: {info['null_count']} NULL")
            print("  Par statut source :", info["metadata_states"])
            print("  Par minutes       :", info["null_by_minutes"])
            print("  Par poste         :", info["null_by_position"])
    for warning in summary["warnings"]:
        print("[AVERTISSEMENT]", warning)
    print("\nRapports :", summary_path, "et", samples_path)
    print("Aucune donnée modifiée.")
    return 0 if summary.get("status") in {"OK_READ_ONLY", "PLAYER_TABLE_ABSENT"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
