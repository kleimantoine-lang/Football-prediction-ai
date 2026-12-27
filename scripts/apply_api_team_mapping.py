"""Apply reviewed exact API-Football team mappings to local PostgreSQL.

No backup is created. The default mode is read-only; pass --apply to write.
Only unique normalized-exact proposals are eligible. Fuzzy and ambiguous
proposals are always excluded. All validations and updates run in one
transaction; any conflict aborts the whole operation.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR))

from src.database.postgres import postgres_connection
from scripts.audit_api_team_mapping import normalize_team_name


def build_exact_mapping_plan(report: dict) -> list[dict]:
    proposals = report.get("team_mapping_proposals")
    if not isinstance(proposals, list):
        raise ValueError("Le rapport ne contient pas team_mapping_proposals.")

    plan = []
    seen_api_ids = set()
    seen_local_ids = set()

    for proposal in proposals:
        if proposal.get("status") != "exact_name_candidate":
            continue

        api_id = proposal.get("api_team_id")
        api_name = proposal.get("api_name")
        candidates = proposal.get("candidates") or []
        exact = [item for item in candidates if item.get("normalized_exact")]

        if api_id is None or not api_name or len(exact) != 1:
            raise ValueError(
                f"Proposition exacte invalide pour {api_name!r} (API ID {api_id})."
            )

        candidate = exact[0]
        local_id = candidate.get("local_team_id")
        local_name = candidate.get("local_name")
        country = candidate.get("country")
        existing_api_id = candidate.get("existing_api_team_id")

        if local_id is None or not local_name or not country:
            raise ValueError(f"Métadonnées locales incomplètes pour {api_name!r}.")
        if normalize_team_name(api_name) != normalize_team_name(local_name):
            raise ValueError(f"Normalisation incohérente pour {api_name!r}.")
        if existing_api_id not in (None, api_id):
            raise ValueError(
                f"Conflit préexistant pour {local_name}: API ID {existing_api_id}."
            )

        api_id, local_id = int(api_id), int(local_id)
        if api_id in seen_api_ids:
            raise ValueError(f"API team ID dupliqué dans le rapport : {api_id}.")
        if local_id in seen_local_ids:
            raise ValueError(f"ID équipe local dupliqué dans le plan : {local_id}.")

        seen_api_ids.add(api_id)
        seen_local_ids.add(local_id)
        plan.append({
            "api_team_id": api_id,
            "api_name": str(api_name),
            "local_team_id": local_id,
            "local_name": str(local_name),
            "country": str(country),
        })

    if not plan:
        raise ValueError("Aucune correspondance exacte éligible.")
    return plan


def validate_database_state(cursor, plan: list[dict]) -> int:
    pending_updates = 0
    for item in plan:
        cursor.execute(
            """
            SELECT id, name, country, api_team_id
            FROM public.teams
            WHERE id = %s
            FOR UPDATE
            """,
            (item["local_team_id"],),
        )
        row = cursor.fetchone()
        if row is None:
            raise ValueError(
                f"Équipe locale introuvable : {item['local_team_id']}."
            )

        local_id, local_name, country, existing_api_id = row
        if str(local_name) != item["local_name"] or str(country) != item["country"]:
            raise ValueError(
                f"Équipe locale modifiée depuis l'audit : {item['local_team_id']}."
            )
        if normalize_team_name(item["api_name"]) != normalize_team_name(local_name):
            raise ValueError(
                f"Le nom local ne correspond plus à {item['api_name']!r}."
            )
        if existing_api_id not in (None, item["api_team_id"]):
            raise ValueError(
                f"Conflit : {local_name} possède déjà api_team_id={existing_api_id}."
            )
        if existing_api_id is None:
            pending_updates += 1

        cursor.execute(
            """
            SELECT id
            FROM public.teams
            WHERE api_team_id = %s AND id <> %s
            """,
            (item["api_team_id"], item["local_team_id"]),
        )
        conflict = cursor.fetchone()
        if conflict:
            raise ValueError(
                f"API team ID {item['api_team_id']} est déjà attribué "
                f"à l'équipe locale {conflict[0]}."
            )
    return pending_updates


def apply_plan(plan: list[dict], apply: bool) -> int:
    updated = 0
    with postgres_connection() as connection:
        try:
            with connection.cursor() as cursor:
                pending_updates = validate_database_state(cursor, plan)
                if apply:
                    for item in plan:
                        cursor.execute(
                            """
                            UPDATE public.teams
                            SET api_team_id = %s
                            WHERE id = %s AND api_team_id IS NULL
                            """,
                            (item["api_team_id"], item["local_team_id"]),
                        )
                        updated += cursor.rowcount
                    if updated != pending_updates:
                        raise RuntimeError(
                            "Le nombre de lignes mises à jour ne correspond pas au plan."
                        )
                    connection.commit()
                else:
                    connection.rollback()
        except Exception:
            connection.rollback()
            raise
    return updated


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Applique uniquement les correspondances exactes validées."
    )
    parser.add_argument(
        "--input", type=Path,
        default=Path("reports/api_team_mapping_audit.json"),
    )
    parser.add_argument(
        "--apply", action="store_true",
        help="Écrit les 69 correspondances exactes après validation complète.",
    )
    args = parser.parse_args()

    if not args.input.is_file():
        print(f"ERREUR : rapport introuvable : {args.input}")
        return 2

    try:
        report = json.loads(args.input.read_text(encoding="utf-8"))
        plan = build_exact_mapping_plan(report)
        updated = apply_plan(plan, apply=args.apply)
    except Exception as error:
        print(f"ÉCHEC : {error}")
        print("Aucune modification validée ; transaction annulée.")
        return 2

    print("=== MAPPING DES IDENTIFIANTS API DES ÉQUIPES ===")
    print(f"Correspondances exactes éligibles : {len(plan)}")
    print("Correspondances ambiguës/fuzzy appliquées : 0")
    print("Sauvegarde préalable : non effectuée (comme demandé).")
    if args.apply:
        print(f"Lignes mises à jour : {updated}")
        print("Transaction PostgreSQL : COMMIT")
    else:
        print("Mode : SIMULATION — aucune écriture PostgreSQL.")
        print("Pour appliquer : ajoute --apply")
    print("Matchs et scores modifiés : 0")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
