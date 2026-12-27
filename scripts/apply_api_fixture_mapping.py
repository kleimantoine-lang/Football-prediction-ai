"""Apply exact API-Football fixture IDs to existing PostgreSQL matches.

Reads the fixture audit report and updates only matches.api_fixture_id.
No scores, dates, statuses, teams, or prediction records are modified.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR))

from src.database.postgres import postgres_connection


def build_fixture_plan(report: dict) -> list[dict]:
    exact = report.get("exact_matches")
    if not isinstance(exact, list) or not exact:
        raise ValueError("Le rapport ne contient aucune correspondance exacte.")

    plan = []
    seen_fixture_ids: set[int] = set()
    seen_match_ids: set[int] = set()
    for item in exact:
        fixture_id = item.get("fixture_id")
        match_id = item.get("local_match_id")
        if fixture_id is None or match_id is None:
            raise ValueError("Correspondance exacte sans fixture_id ou local_match_id.")
        fixture_id, match_id = int(fixture_id), int(match_id)
        if fixture_id in seen_fixture_ids:
            raise ValueError(f"API fixture ID dupliqué dans le rapport : {fixture_id}.")
        if match_id in seen_match_ids:
            raise ValueError(f"Match local associé à plusieurs fixtures : {match_id}.")
        if not item.get("home_api_id") or not item.get("away_api_id"):
            raise ValueError(f"IDs équipes API manquants pour la fixture {fixture_id}.")
        seen_fixture_ids.add(fixture_id)
        seen_match_ids.add(match_id)
        plan.append({
            "fixture_id": fixture_id,
            "match_id": match_id,
            "home_api_id": int(item["home_api_id"]),
            "away_api_id": int(item["away_api_id"]),
        })
    return plan


def apply_fixture_plan(plan: list[dict]) -> int:
    updated = 0
    with postgres_connection() as connection:
        try:
            with connection.cursor() as cursor:
                for item in plan:
                    cursor.execute(
                        """
                        SELECT m.api_fixture_id,
                               home.api_team_id,
                               away.api_team_id
                        FROM public.matches AS m
                        JOIN public.teams AS home ON home.id = m.home_team_id
                        JOIN public.teams AS away ON away.id = m.away_team_id
                        WHERE m.id = %s
                        FOR UPDATE OF m
                        """,
                        (item["match_id"],),
                    )
                    row = cursor.fetchone()
                    if row is None:
                        raise ValueError(f"Match local introuvable : {item['match_id']}.")
                    existing_fixture_id, home_api_id, away_api_id = row
                    if existing_fixture_id not in (None, item["fixture_id"]):
                        raise ValueError(
                            f"Le match {item['match_id']} possède déjà "
                            f"api_fixture_id={existing_fixture_id}."
                        )
                    if home_api_id is not None and int(home_api_id) != item["home_api_id"]:
                        raise ValueError(f"Équipe domicile incohérente pour le match {item['match_id']}.")
                    if away_api_id is not None and int(away_api_id) != item["away_api_id"]:
                        raise ValueError(f"Équipe extérieure incohérente pour le match {item['match_id']}.")

                    cursor.execute(
                        """
                        SELECT id FROM public.matches
                        WHERE api_fixture_id = %s AND id <> %s
                        """,
                        (item["fixture_id"], item["match_id"]),
                    )
                    conflict = cursor.fetchone()
                    if conflict:
                        raise ValueError(
                            f"API fixture ID {item['fixture_id']} déjà utilisé "
                            f"par le match local {conflict[0]}."
                        )

                    if existing_fixture_id is None:
                        cursor.execute(
                            """
                            UPDATE public.matches
                            SET api_fixture_id = %s
                            WHERE id = %s AND api_fixture_id IS NULL
                            """,
                            (item["fixture_id"], item["match_id"]),
                        )
                        updated += cursor.rowcount
            connection.commit()
        except Exception:
            connection.rollback()
            raise
    return updated


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Associe les IDs API-Football aux matchs exacts déjà identifiés."
    )
    parser.add_argument(
        "--input", type=Path,
        default=Path("reports/api_fixture_mapping_audit.json"),
    )
    args = parser.parse_args()
    try:
        report = json.loads(args.input.read_text(encoding="utf-8"))
        plan = build_fixture_plan(report)
        updated = apply_fixture_plan(plan)
    except Exception as error:
        print(f"ÉCHEC : {error}")
        print("Transaction annulée.")
        return 2

    print(f"Correspondances exactes traitées : {len(plan)}")
    print(f"Identifiants de fixtures renseignés : {updated}")
    print("Scores, dates, statuts et équipes modifiés : 0")
    print("Transaction PostgreSQL : COMMIT")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
