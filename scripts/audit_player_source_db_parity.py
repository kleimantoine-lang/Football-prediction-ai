"""Compare historical player JSONL with local PostgreSQL, read-only.

No network/API calls and no SQL writes. Identifies source observations missing
from PostgreSQL, unexpected DB observations, and value/metadata mismatches.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
SOURCE = ROOT / "data" / "player_data_audit" / "player_match_stats.jsonl"
FIELDS = (
    "minutes", "goals", "assists", "total_shots", "shots_on_target",
    "key_passes", "total_passes", "tackles",
)
PROVIDER = "api_football"


def load_source(path: Path) -> dict[tuple[int, int], dict[str, Any]]:
    if not path.is_file():
        raise FileNotFoundError(path)
    records: dict[tuple[int, int], dict[str, Any]] = {}
    with path.open(encoding="utf-8") as handle:
        for line_no, line in enumerate(handle, 1):
            if not line.strip():
                continue
            row = json.loads(line)
            key = (int(row["fixture_id"]), int(row["player_id"]))
            if key in records:
                raise ValueError(f"Doublon source fixture/joueur {key}, ligne {line_no}")
            records[key] = row
    return records


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", type=Path, default=SOURCE)
    parser.add_argument("--out", type=Path, default=ROOT / "reports" / "player_source_db_parity")
    args = parser.parse_args()

    os.environ["DATABASE_TARGET"] = "local"
    from src.database.postgres import connect_postgres, get_database_target

    if get_database_target() != "local":
        raise RuntimeError("ARRÊT : la cible PostgreSQL n'est pas locale.")

    source = load_source(args.file)
    args.out.mkdir(parents=True, exist_ok=True)

    connection = connect_postgres()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION READ ONLY")
            cursor.execute("SELECT current_database(), inet_server_addr()::text, inet_server_port()")
            db_name, server, port = cursor.fetchone()
            if db_name != "football_prediction":
                raise RuntimeError(
                    f"Base inattendue : {db_name!r}; 'football_prediction' était attendue."
                )
            cursor.execute(
                """
                SELECT provider_fixture_id, provider_player_id, player_name,
                       team_name_snapshot, position,
                       minutes, goals, assists, total_shots, shots_on_target,
                       key_passes, total_passes, tackles,
                       raw_values, field_status
                FROM public.player_match_stats
                WHERE provider = %s
                ORDER BY provider_fixture_id, provider_player_id
                """,
                (PROVIDER,),
            )
            rows = cursor.fetchall()

        db: dict[tuple[int, int], dict[str, Any]] = {}
        duplicate_db_keys: list[dict[str, Any]] = []
        for row in rows:
            key = (int(row[0]), int(row[1]))
            if key in db:
                duplicate_db_keys.append({"fixture_id": key[0], "player_id": key[1]})
                continue
            db[key] = {
                "player_name": row[2],
                "team_name_snapshot": row[3],
                "position": row[4],
                **{field: row[5 + i] for i, field in enumerate(FIELDS)},
                "raw_values": row[13] if isinstance(row[13], dict) else {},
                "field_status": row[14] if isinstance(row[14], dict) else {},
            }

        source_keys, db_keys = set(source), set(db)
        missing_keys = sorted(source_keys - db_keys)
        extra_keys = sorted(db_keys - source_keys)
        source_only = []
        for fixture_id, player_id in missing_keys:
            item = source[(fixture_id, player_id)]
            source_only.append({
                "fixture_id": fixture_id,
                "player_id": player_id,
                "date": item.get("date"),
                "league": item.get("league"),
                "team": item.get("team"),
                "player_name": item.get("player_name"),
                "position": item.get("position"),
                "minutes": item.get("minutes"),
            })
        db_only = [
            {"fixture_id": fixture_id, "player_id": player_id,
             "player_name": db[(fixture_id, player_id)]["player_name"]}
            for fixture_id, player_id in extra_keys
        ]

        mismatches: list[dict[str, Any]] = []
        for key in sorted(source_keys & db_keys):
            src, stored = source[key], db[key]
            raw = src.get("raw_values") if isinstance(src.get("raw_values"), dict) else {}
            status = src.get("field_status") if isinstance(src.get("field_status"), dict) else {}
            comparisons = {
                "player_name": (src.get("player_name"), stored["player_name"]),
                "team_name_snapshot": (src.get("team"), stored["team_name_snapshot"]),
                "position": (src.get("position"), stored["position"]),
            }
            for field in FIELDS:
                comparisons[field] = (raw.get(field), stored[field])
                comparisons[f"field_status.{field}"] = (
                    status.get(field), stored["field_status"].get(field)
                )
                comparisons[f"raw_values.{field}"] = (raw.get(field), stored["raw_values"].get(field))
            for field, (expected, actual) in comparisons.items():
                if expected != actual:
                    mismatches.append({
                        "fixture_id": key[0], "player_id": key[1],
                        "player_name": src.get("player_name"),
                        "field": field,
                        "source_value": json.dumps(expected, ensure_ascii=False),
                        "database_value": json.dumps(actual, ensure_ascii=False),
                    })

        source_by_fixture = Counter(fid for fid, _ in source_keys)
        db_by_fixture = Counter(fid for fid, _ in db_keys)
        fixture_diffs = []
        for fixture_id in sorted(set(source_by_fixture) | set(db_by_fixture)):
            s_count, d_count = source_by_fixture[fixture_id], db_by_fixture[fixture_id]
            if s_count != d_count:
                fixture_diffs.append({
                    "fixture_id": fixture_id,
                    "source_observations": s_count,
                    "database_observations": d_count,
                    "difference": s_count - d_count,
                })

        summary = {
            "mode": "READ ONLY",
            "database": db_name,
            "server": server,
            "port": port,
            "provider": PROVIDER,
            "api_calls": 0,
            "writes": 0,
            "source_observations": len(source),
            "database_observations": len(db),
            "source_only_observations": len(missing_keys),
            "database_only_observations": len(extra_keys),
            "field_or_metadata_mismatches": len(mismatches),
            "duplicate_database_keys": len(duplicate_db_keys),
            "fixtures_with_count_difference": len(fixture_diffs),
            "fixture_count_differences": fixture_diffs,
            "note": (
                "Source-only rows are not automatically inserted. First determine "
                "whether they were deliberately excluded or omitted by an incomplete import."
            ),
        }
        (args.out / "summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        write_csv(args.out / "source_only_observations.csv", source_only)
        write_csv(args.out / "database_only_observations.csv", db_only)
        write_csv(args.out / "field_mismatches.csv", mismatches)
        write_csv(args.out / "fixture_count_differences.csv", fixture_diffs)

        print("=" * 72)
        print("PARITÉ SOURCE HISTORIQUE / POSTGRESQL LOCAL")
        print("=" * 72)
        print(f"Base : {db_name} | serveur : {server}:{port}")
        print(f"Source JSONL : {len(source)} observations")
        print(f"PostgreSQL   : {len(db)} observations")
        print(f"Présentes dans la source mais absentes de PostgreSQL : {len(missing_keys)}")
        print(f"Présentes dans PostgreSQL mais absentes de la source : {len(extra_keys)}")
        print(f"Différences de valeurs/métadonnées : {len(mismatches)}")
        print(f"Doublons de clés PostgreSQL : {len(duplicate_db_keys)}")
        print(f"Fixtures avec un écart de volume : {len(fixture_diffs)}")
        print(f"Rapports : {args.out}")
        print("Appels API : 0 | Écritures : 0 | Aucune donnée modifiée.")
        return 0
    finally:
        connection.rollback()
        connection.close()


if __name__ == "__main__":
    raise SystemExit(main())
