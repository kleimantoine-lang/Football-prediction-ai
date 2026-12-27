"""Build a read-only review report for API-Football team identity mapping.

Consumes an existing fixture audit JSON, so it makes ZERO API calls.
No database rows are inserted, updated or deleted. Fuzzy suggestions are never
accepted automatically; they must be reviewed before a mapping is applied.
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
import unicodedata
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR))

from src.database.postgres import postgres_connection

IGNORED_NAME_TOKENS = {
    "fc", "cf", "afc", "sc", "ac", "as", "club", "football",
    "futbol", "calcio", "de", "the",
}


def normalize_team_name(value: str | None) -> str:
    """Normalize accents, punctuation and common club suffix tokens."""
    value = unicodedata.normalize("NFKD", value or "")
    value = "".join(char for char in value if not unicodedata.combining(char))
    tokens = re.findall(r"[a-z0-9]+", value.casefold())
    tokens = [token for token in tokens if token not in IGNORED_NAME_TOKENS]
    return " ".join(tokens)


def similarity(left: str, right: str) -> float:
    """Conservative name similarity combining sequence and token overlap."""
    left_norm = normalize_team_name(left)
    right_norm = normalize_team_name(right)
    if not left_norm or not right_norm:
        return 0.0
    if left_norm == right_norm:
        return 1.0
    sequence = difflib.SequenceMatcher(None, left_norm, right_norm).ratio()
    left_tokens, right_tokens = set(left_norm.split()), set(right_norm.split())
    overlap = len(left_tokens & right_tokens) / max(len(left_tokens | right_tokens), 1)
    return round(0.65 * sequence + 0.35 * overlap, 4)


def load_api_teams(report: dict) -> list[dict]:
    """Extract unique API team IDs/names from exact and unmatched fixtures."""
    teams: dict[int, dict] = {}
    fixtures = list(report.get("exact_matches", []))
    fixtures.extend(report.get("ambiguous_matches", []))
    fixtures.extend(report.get("unmatched_api_fixtures", []))
    for fixture in fixtures:
        for side in ("home", "away"):
            api_id = fixture.get(f"{side}_api_id")
            name = fixture.get(f"{side}_name") or fixture.get(side)
            if api_id is None or not name:
                raise ValueError(
                    "Le rapport fixture ne contient pas les IDs API complets "
                    "pour toutes les équipes. Relance audit_api_fixture_mapping.py "
                    "avec la version mise à jour avant cet audit."
                )
            api_id = int(api_id)
            value = {"api_team_id": api_id, "api_name": str(name)}
            previous = teams.get(api_id)
            if previous and previous["api_name"] != value["api_name"]:
                raise ValueError(
                    f"API team ID {api_id} has conflicting names: "
                    f"{previous['api_name']!r} / {value['api_name']!r}"
                )
            teams[api_id] = value
    return sorted(teams.values(), key=lambda item: item["api_name"].casefold())


def load_local_teams() -> list[dict]:
    with postgres_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION READ ONLY")
            cursor.execute(
                """
                SELECT id, name, country, api_team_id
                FROM public.teams
                ORDER BY name, id
                """
            )
            rows = cursor.fetchall()
            connection.rollback()
    return [
        {"local_team_id": row[0], "local_name": row[1],
         "country": row[2], "existing_api_team_id": row[3]}
        for row in rows
    ]


def build_mapping_report(api_teams: list[dict], local_teams: list[dict],
                         top_n: int = 5) -> dict:
    proposals = []
    for api_team in api_teams:
        ranked = []
        for local_team in local_teams:
            score = similarity(api_team["api_name"], local_team["local_name"])
            ranked.append({
                **local_team,
                "similarity": score,
                "normalized_exact": (
                    normalize_team_name(api_team["api_name"])
                    == normalize_team_name(local_team["local_name"])
                ),
            })
        ranked.sort(
            key=lambda item: (
                item["normalized_exact"], item["similarity"],
                item["local_team_id"]
            ),
            reverse=True,
        )
        exact = [item for item in ranked if item["normalized_exact"]]
        if len(exact) == 1:
            status = "exact_name_candidate"
        elif len(exact) > 1:
            status = "ambiguous_exact_name"
        elif ranked and ranked[0]["similarity"] >= 0.80:
            status = "strong_candidate_requires_review"
        elif ranked and ranked[0]["similarity"] >= 0.60:
            status = "possible_candidate_requires_review"
        else:
            status = "no_reliable_candidate"

        proposals.append({
            **api_team,
            "status": status,
            "candidates": ranked[:top_n],
            "automatic_mapping": False,
        })

    counts = {}
    for item in proposals:
        counts[item["status"]] = counts.get(item["status"], 0) + 1
    return {
        "api_teams": len(api_teams),
        "local_teams": len(local_teams),
        "status_counts": counts,
        "team_mapping_proposals": proposals,
        "automatic_mappings_applied": 0,
        "business_data_modified": False,
        "requires_human_review": True,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Propose des correspondances d'équipes sans modifier PostgreSQL."
    )
    parser.add_argument(
        "--input", type=Path,
        default=Path("reports/api_fixture_mapping_audit.json"),
    )
    parser.add_argument(
        "--output", type=Path,
        default=Path("reports/api_team_mapping_audit.json"),
    )
    args = parser.parse_args()

    if not args.input.is_file():
        print(f"ERREUR : rapport fixture introuvable : {args.input}")
        return 2
    try:
        fixture_report = json.loads(args.input.read_text(encoding="utf-8"))
        api_teams = load_api_teams(fixture_report)
        if not api_teams:
            raise ValueError(
                "Aucune équipe API trouvée. Le rapport doit contenir "
                "exact_matches et/ou unmatched_api_fixtures avec les IDs API."
            )
        local_teams = load_local_teams()
        report = build_mapping_report(api_teams, local_teams)
    except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError) as error:
        print(f"ERREUR : {error}")
        return 2

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("=== AUDIT DES IDENTIFIANTS ÉQUIPES ===")
    print(f"Équipes API uniques : {report['api_teams']}")
    print(f"Équipes locales : {report['local_teams']}")
    for status, count in sorted(report["status_counts"].items()):
        print(f"{status} : {count}")
    print(f"Rapport : {args.output}")
    print("Appels API : 0")
    print("Écritures PostgreSQL : 0")
    print("Aucune correspondance n'est appliquée automatiquement.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
