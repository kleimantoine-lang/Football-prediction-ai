"""Read-only audit of provider player identities in LOCAL PostgreSQL.

This script performs no API calls and never writes to PostgreSQL.
It reports provider IDs associated with multiple names/teams and checks
whether stored raw_payload identity fields agree with normalized columns.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import unicodedata
from collections import defaultdict
from pathlib import Path
from typing import Any

EXPECTED_DATABASE = "football_prediction"
DEFAULT_OUTPUT_DIR = Path("reports/player_identity_audit")


def normalize_player_name(value: Any) -> str:
    """Normalize accents, case and punctuation without guessing aliases."""
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = text.casefold()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


def _distinct(values: list[Any]) -> list[str]:
    return sorted({str(value).strip() for value in values if value is not None and str(value).strip()})


def _as_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def analyze_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Group observations by provider identity and classify review candidates."""
    grouped: dict[tuple[str, int], list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[(str(row.get("provider") or "unknown"), int(row["provider_player_id"]))].append(row)

    players: list[dict[str, Any]] = []
    flagged_observations: list[dict[str, Any]] = []
    for (provider, player_id), observations in sorted(grouped.items()):
        names = _distinct([row.get("player_name") for row in observations])
        normalized_names = sorted({
            normalize_player_name(name) for name in names if normalize_player_name(name)
        })
        team_keys = set()
        team_names = set()
        for row in observations:
            team_id = row.get("team_id")
            team_name = str(row.get("team_name") or "").strip()
            if team_id is not None:
                team_keys.add(f"id:{team_id}")
            elif team_name:
                team_keys.add(f"name:{normalize_player_name(team_name)}")
            if team_name:
                team_names.add(team_name)

        raw_id_mismatches = []
        raw_fixture_mismatches = []
        raw_name_mismatches = []
        raw_identity_missing = 0
        for row in observations:
            raw_id = _as_int(row.get("raw_player_id"))
            raw_fixture = _as_int(row.get("raw_fixture_id"))
            if row.get("raw_player_id") is None:
                raw_identity_missing += 1
            elif raw_id != player_id:
                raw_id_mismatches.append(int(row["provider_fixture_id"]))
            if row.get("raw_fixture_id") is not None and raw_fixture != _as_int(row.get("provider_fixture_id")):
                raw_fixture_mismatches.append(int(row["provider_fixture_id"]))
            raw_name = row.get("raw_player_name")
            if raw_name and normalize_player_name(raw_name) != normalize_player_name(row.get("player_name")):
                raw_name_mismatches.append(int(row["provider_fixture_id"]))

        if raw_id_mismatches or raw_fixture_mismatches:
            classification, priority = "raw_identity_mismatch", "critical"
        elif len(team_keys) > 1 and len(normalized_names) > 1:
            classification, priority = "multiple_teams_and_names", "high"
        elif len(team_keys) > 1:
            classification, priority = "multiple_teams_review", "high"
        elif raw_name_mismatches:
            classification, priority = "raw_player_name_mismatch", "medium"
        elif len(normalized_names) > 1:
            classification, priority = "name_variants_review", "medium"
        elif len(names) > 1 or raw_name_mismatches:
            classification, priority = "formatting_variants", "low"
        else:
            classification, priority = "consistent", "none"

        competitions = _distinct([row.get("competition") for row in observations])
        dates = _distinct([row.get("match_date") for row in observations])
        fixtures = _distinct([row.get("provider_fixture_id") for row in observations])
        summary = {
            "provider": provider,
            "provider_player_id": player_id,
            "classification": classification,
            "priority": priority,
            "observation_count": len(observations),
            "fixture_count": len(fixtures),
            "name_count": len(names),
            "normalized_name_count": len(normalized_names),
            "team_count": len(team_keys),
            "names": names,
            "teams": sorted(team_names),
            "competitions": competitions,
            "first_match_date": dates[0] if dates else "",
            "last_match_date": dates[-1] if dates else "",
            "raw_player_id_mismatch_count": len(raw_id_mismatches),
            "raw_fixture_id_mismatch_count": len(raw_fixture_mismatches),
            "raw_player_name_mismatch_count": len(raw_name_mismatches),
            "raw_identity_missing_count": raw_identity_missing,
            "mismatch_fixture_ids": sorted(set(raw_id_mismatches + raw_fixture_mismatches)),
        }
        players.append(summary)
        if classification != "consistent":
            flagged_observations.extend(
                {**row, "audit_classification": classification, "audit_priority": priority}
                for row in observations
            )

    flagged = [player for player in players if player["classification"] != "consistent"]
    return {
        "database": EXPECTED_DATABASE,
        "read_only": True,
        "api_calls": 0,
        "observation_count": len(rows),
        "distinct_provider_players": len(players),
        "flagged_provider_players": len(flagged),
        "classification_counts": {
            classification: sum(1 for player in players if player["classification"] == classification)
            for classification in sorted({player["classification"] for player in players})
        },
        "players": players,
        "flagged_players": flagged,
        "flagged_observations": flagged_observations,
    }


def write_reports(report: dict[str, Any], output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "identity_audit.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )

    summary_fields = [
        "provider", "provider_player_id", "classification", "priority",
        "observation_count", "fixture_count", "name_count", "normalized_name_count",
        "team_count", "names", "teams", "competitions", "first_match_date",
        "last_match_date", "raw_player_id_mismatch_count",
        "raw_fixture_id_mismatch_count", "raw_player_name_mismatch_count",
        "raw_identity_missing_count", "mismatch_fixture_ids",
    ]
    with (output_dir / "identity_audit_summary.csv").open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=summary_fields)
        writer.writeheader()
        for player in report["flagged_players"]:
            writer.writerow({
                **player,
                "names": " | ".join(player["names"]),
                "teams": " | ".join(player["teams"]),
                "competitions": " | ".join(player["competitions"]),
                "mismatch_fixture_ids": " | ".join(map(str, player["mismatch_fixture_ids"])),
            })

    detail_fields = [
        "provider", "provider_player_id", "player_name", "team_id", "team_name",
        "provider_fixture_id", "match_id", "match_date", "competition", "position",
        "minutes", "raw_player_id", "raw_player_name", "raw_fixture_id",
        "audit_classification", "audit_priority",
    ]
    with (output_dir / "identity_audit_observations.csv").open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=detail_fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(report["flagged_observations"])


def load_database_rows() -> list[dict[str, Any]]:
    """Read identity observations from the local database in a read-only transaction."""
    os.environ["DATABASE_TARGET"] = "local"
    from src.database.postgres import connect_postgres, get_database_target

    if get_database_target() != "local":
        raise RuntimeError("Sécurité : DATABASE_TARGET doit être 'local'.")

    connection = connect_postgres()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION READ ONLY")
            cursor.execute("SELECT current_database()")
            database_name = cursor.fetchone()[0]
            if database_name != EXPECTED_DATABASE:
                raise RuntimeError(
                    f"Sécurité : base attendue {EXPECTED_DATABASE!r}, base connectée {database_name!r}."
                )

            cursor.execute("""
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = 'public'
                  AND table_name IN ('player_match_stats', 'matches', 'teams')
            """)
            found = {row[0] for row in cursor.fetchall()}
            required = {"player_match_stats", "matches", "teams"}
            if found != required:
                raise RuntimeError(f"Schéma requis absent : {sorted(required - found)}")

            cursor.execute("""
                SELECT
                    p.provider,
                    p.provider_player_id,
                    p.player_name,
                    p.team_id,
                    COALESCE(t.name, p.team_name_snapshot) AS team_name,
                    p.match_id,
                    p.provider_fixture_id,
                    m.match_date::text AS match_date,
                    m.competition,
                    p.position,
                    p.minutes,
                    p.raw_payload->>'player_id' AS raw_player_id,
                    p.raw_payload->>'player_name' AS raw_player_name,
                    p.raw_payload->>'fixture_id' AS raw_fixture_id
                FROM public.player_match_stats p
                JOIN public.matches m ON m.id = p.match_id
                LEFT JOIN public.teams t ON t.id = p.team_id
                ORDER BY p.provider, p.provider_player_id, m.match_date, p.provider_fixture_id
            """)
            columns = [item.name for item in cursor.description]
            return [dict(zip(columns, values)) for values in cursor.fetchall()]
    finally:
        connection.rollback()
        connection.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args()

    rows = load_database_rows()
    report = analyze_rows(rows)
    write_reports(report, args.output_dir)

    print("AUDIT IDENTITÉS JOUEURS — LECTURE SEULE")
    print(f"Base : {report['database']}")
    print(f"Observations analysées : {report['observation_count']}")
    print(f"Identifiants fournisseur : {report['distinct_provider_players']}")
    print(f"Identifiants à examiner : {report['flagged_provider_players']}")
    print(f"Appels API : {report['api_calls']}")
    print(f"Rapports : {args.output_dir.resolve()}")
    print("Aucune donnée PostgreSQL modifiée.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
