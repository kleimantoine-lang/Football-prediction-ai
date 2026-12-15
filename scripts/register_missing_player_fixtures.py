"""Register the two verified 2024/25 promotion/relegation playoff fixtures.

Default mode is READ ONLY. No API calls and no player-stat imports are performed.
Writes require --apply, a non-empty local backup file, and an exact confirmation.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

SOURCE_FILE = ROOT / "data" / "player_data_audit" / "player_match_stats.jsonl"
EXPECTED_DATABASE = "football_prediction"
PROVIDER = "api_football"
CONFIRMATION = "REGISTER-VERIFIED-PLAYOFFS"

FIXTURES = {
    1375858: {
        "date": "2025-05-21", "competition": "Ligue 1", "country": "France",
        "home": "Metz", "away": "Reims", "home_goals": 1, "away_goals": 1,
        "expected_observations": 40,
    },
    1375863: {
        "date": "2025-05-26", "competition": "Bundesliga", "country": "Allemagne",
        "home": "SV Elversberg", "away": "1. FC Heidenheim",
        "home_goals": 1, "away_goals": 2, "expected_observations": 40,
    },
}

ALIASES = {
    "metz": {"metz", "fc metz"},
    "reims": {"reims", "stade de reims"},
    "elversberg": {"elversberg", "sv elversberg", "sv 07 elversberg"},
    "heidenheim": {"heidenheim", "1 fc heidenheim", "1 fc heidenheim 1846"},
}


def normalize_team(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = text.casefold()
    text = re.sub(r"[^a-z0-9 ]", " ", text)
    return " ".join(text.split())


def team_key(value: Any) -> str:
    normalized = normalize_team(value)
    for canonical, names in ALIASES.items():
        if normalized in names:
            return canonical
    return normalized


def load_and_validate_source(path: Path) -> dict[int, list[dict[str, Any]]]:
    if not path.is_file():
        raise FileNotFoundError(f"Fichier historique introuvable : {path}")
    grouped: dict[int, list[dict[str, Any]]] = defaultdict(list)
    seen: set[tuple[int, int]] = set()

    with path.open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
                fixture_id = int(row["fixture_id"])
                player_id = int(row["player_id"])
            except (json.JSONDecodeError, KeyError, TypeError, ValueError) as error:
                raise ValueError(f"Ligne JSONL {line_number} invalide : {error}") from error
            if fixture_id not in FIXTURES:
                continue

            key = (fixture_id, player_id)
            if key in seen:
                raise ValueError(f"Doublon fixture/joueur dans le JSONL : {key}")

            expected = FIXTURES[fixture_id]
            if str(row.get("date", ""))[:10] != expected["date"]:
                raise ValueError(f"Date source incohérente pour {fixture_id}, ligne {line_number}")
            if str(row.get("league", "")).strip() != expected["competition"]:
                raise ValueError(f"Compétition source incohérente pour {fixture_id}, ligne {line_number}")
            if team_key(row.get("home")) != team_key(expected["home"]):
                raise ValueError(f"Équipe domicile incohérente pour {fixture_id}")
            if team_key(row.get("away")) != team_key(expected["away"]):
                raise ValueError(f"Équipe extérieure incohérente pour {fixture_id}")
            if team_key(row.get("team")) not in {
                team_key(expected["home"]), team_key(expected["away"])
            }:
                raise ValueError(f"Équipe du joueur incohérente pour {fixture_id}, ligne {line_number}")
            if not row.get("player_name"):
                raise ValueError(f"Nom joueur absent à la ligne {line_number}")

            seen.add(key)
            grouped[fixture_id].append(row)

    for fixture_id, expected in FIXTURES.items():
        count = len(grouped[fixture_id])
        if count != expected["expected_observations"]:
            raise ValueError(
                f"Nombre d'observations inattendu pour {fixture_id}: "
                f"{count}, attendu {expected['expected_observations']}"
            )
    return dict(grouped)


def resolve_team(cursor, name: str, country: str) -> tuple[int, str]:
    cursor.execute(
        "SELECT id, name FROM public.teams WHERE country = %s ORDER BY id",
        (country,),
    )
    matches = [row for row in cursor.fetchall() if team_key(row[1]) == team_key(name)]
    if len(matches) != 1:
        raise RuntimeError(
            f"Référentiel équipe ambigu ou absent pour {name!r} ({country}): {matches!r}"
        )
    return matches[0][0], matches[0][1]


def table_counts(cursor) -> tuple[int, int, int, int]:
    cursor.execute("""
        SELECT
            (SELECT COUNT(*) FROM public.matches),
            (SELECT COUNT(*) FROM public.teams),
            (SELECT COUNT(*) FROM public.prediction_history),
            (SELECT COUNT(*) FROM public.player_match_stats)
    """)
    return tuple(cursor.fetchone())


def inspect_fixture(cursor, fixture_id: int, fixture: dict[str, Any]) -> dict[str, Any]:
    home_id, home_db_name = resolve_team(cursor, fixture["home"], fixture["country"])
    away_id, away_db_name = resolve_team(cursor, fixture["away"], fixture["country"])

    cursor.execute("""
        SELECT m.id, m.competition, m.match_date, ht.name, at.name,
               m.home_goals, m.away_goals, m.status
        FROM public.matches m
        JOIN public.teams ht ON ht.id = m.home_team_id
        JOIN public.teams at ON at.id = m.away_team_id
        WHERE m.match_date = %s
          AND (
              (m.home_team_id = %s AND m.away_team_id = %s)
              OR (m.home_team_id = %s AND m.away_team_id = %s)
          )
        ORDER BY m.id
    """, (fixture["date"], home_id, away_id, away_id, home_id))
    existing = cursor.fetchall()
    if existing:
        raise RuntimeError(
            f"Match déjà présent à cette date (toute compétition/orientation) "
            f"pour fixture {fixture_id}: {existing!r}. Aucun doublon ne sera créé."
        )

    cursor.execute("""
        SELECT COUNT(*) FROM public.player_match_stats
        WHERE provider = %s AND provider_fixture_id = %s
    """, (PROVIDER, fixture_id))
    stats_count = cursor.fetchone()[0]
    if stats_count:
        raise RuntimeError(
            f"{stats_count} statistiques existent déjà pour fixture {fixture_id}; examen manuel requis."
        )

    return {
        "fixture_id": fixture_id, "date": fixture["date"],
        "competition": fixture["competition"], "home_id": home_id,
        "home_db_name": home_db_name, "away_id": away_id,
        "away_db_name": away_db_name, "home_goals": fixture["home_goals"],
        "away_goals": fixture["away_goals"],
        "observations": fixture["expected_observations"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", type=Path, default=SOURCE_FILE)
    parser.add_argument("--apply", action="store_true",
                        help="Insérer les deux rencontres dans PostgreSQL local.")
    parser.add_argument("--backup", type=Path,
                        help="Sauvegarde PostgreSQL locale fraîche et vérifiée.")
    parser.add_argument("--confirm",
                        help=f"Confirmation explicite: {CONFIRMATION}")
    args = parser.parse_args()

    if args.apply:
        if not args.backup or not args.backup.is_file() or args.backup.stat().st_size <= 0:
            parser.error("--apply exige --backup vers une sauvegarde existante et non vide.")
        if args.confirm != CONFIRMATION:
            parser.error(f"--apply exige --confirm {CONFIRMATION!r}.")
    elif args.backup or args.confirm:
        parser.error("--backup et --confirm ne sont acceptés qu'avec --apply.")

    grouped = load_and_validate_source(args.file)
    print(f"Fichier source : {args.file}")
    for fixture_id in sorted(FIXTURES):
        fixture = FIXTURES[fixture_id]
        print(
            f"Fixture {fixture_id}: {len(grouped[fixture_id])} observations validées — "
            f"{fixture['home']} - {fixture['away']}"
        )

    from src.database.postgres import connect_postgres

    connection = connect_postgres()
    try:
        with connection.cursor() as cursor:
            if not args.apply:
                cursor.execute("SET TRANSACTION READ ONLY")
            else:
                cursor.execute("LOCK TABLE public.matches IN SHARE ROW EXCLUSIVE MODE")
                cursor.execute("LOCK TABLE public.player_match_stats IN SHARE ROW EXCLUSIVE MODE")

            cursor.execute(
                "SELECT current_database(), inet_server_addr()::text, inet_server_port()"
            )
            database, server, port = cursor.fetchone()
            if database != EXPECTED_DATABASE:
                raise RuntimeError(
                    f"Base inattendue {database!r}; attendu {EXPECTED_DATABASE!r}."
                )
            print(f"Base vérifiée : {database} | serveur : {server}:{port}")

            counts_before = table_counts(cursor)
            prepared = [
                inspect_fixture(cursor, fixture_id, FIXTURES[fixture_id])
                for fixture_id in sorted(FIXTURES)
            ]

            print("\\nRENCONTRES À ENREGISTRER")
            for item in prepared:
                print(
                    f"- {item['date']} | {item['competition']} | "
                    f"{item['home_db_name']} {item['home_goals']}-"
                    f"{item['away_goals']} {item['away_db_name']} | "
                    f"API fixture {item['fixture_id']} | "
                    f"{item['observations']} observations joueurs"
                )

            if not args.apply:
                connection.rollback()
                print("\\nSIMULATION TERMINÉE — aucune donnée modifiée.")
                return 0

            inserted_ids = []
            for item in prepared:
                cursor.execute("""
                    INSERT INTO public.matches
                        (competition, match_date, home_team_id, away_team_id,
                         home_goals, away_goals, status)
                    VALUES (%s, %s, %s, %s, %s, %s, 'finished')
                    RETURNING id
                """, (
                    item["competition"], item["date"], item["home_id"],
                    item["away_id"], item["home_goals"], item["away_goals"],
                ))
                inserted_ids.append(cursor.fetchone()[0])

            counts_after = table_counts(cursor)
            expected_after = (
                counts_before[0] + 2, counts_before[1],
                counts_before[2], counts_before[3],
            )
            if counts_after != expected_after:
                raise RuntimeError(
                    f"Contrôle des volumes échoué: avant={counts_before}, "
                    f"après={counts_after}, attendu={expected_after}. Rollback."
                )

            connection.commit()
            print("\\nENREGISTREMENT VALIDÉ.")
            print(f"Identifiants internes créés : {inserted_ids}")
            print("Deux matchs ajoutés; équipes, prédictions et statistiques inchangées.")
            print("Les 80 statistiques joueurs ne sont PAS importées par ce script.")
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
