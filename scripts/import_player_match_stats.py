"""Safely import audited API-Football player-match observations into LOCAL PostgreSQL.

Default mode is read-only (dry run). No API calls are made.
Apply requires --apply, a verified backup file, and explicit exclusions
for any fixtures that cannot be mapped to public.matches.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DATA = ROOT / "data" / "player_data_audit" / "player_match_stats.jsonl"
EXPECTED_DATABASE = "football_prediction"
PROVIDER = "api_football"
STAT_FIELDS = (
    "minutes",
    "goals",
    "assists",
    "total_shots",
    "shots_on_target",
    "key_passes",
    "total_passes",
    "tackles",
)
ALLOWED_STATUSES = {"value", "zero", "null", "missing"}

# Kept aligned with scripts/audit_all_match_mappings.py.
ALIAS_GROUPS = [
    ("wolves", "wolverhampton wanderers", "wolverhampton wanderers fc"),
    ("west ham", "west ham united", "west ham united fc"),
    ("newcastle", "newcastle united", "newcastle united fc"),
    ("leicester", "leicester city", "leicester city fc"),
    ("tottenham", "tottenham hotspur", "tottenham hotspur fc", "spurs"),
    ("ipswich", "ipswich town", "ipswich town fc"),
    ("brighton", "brighton hove albion", "brighton hove albion fc"),
    ("manchester united", "man united", "man utd", "manchester united fc"),
    ("manchester city", "man city", "manchester city fc"),
    ("bournemouth", "afc bournemouth"),
    ("alaves", "deportivo alaves", "cd alaves"),
    ("atletico madrid", "club atletico de madrid", "atletico"),
    ("barcelona", "fc barcelona"),
    ("celta vigo", "rc celta", "rc celta de vigo", "celta de vigo"),
    ("espanyol", "rcd espanyol de barcelona", "espanyol barcelona"),
    ("mallorca", "rcd mallorca"),
    ("las palmas", "ud las palmas"),
    ("leganes", "cd leganes"),
    ("osasuna", "ca osasuna"),
    ("real betis", "real betis balompie"),
    ("real madrid", "real madrid cf"),
    ("real sociedad", "real sociedad de futbol"),
    ("valladolid", "real valladolid", "real valladolid cf"),
    ("rayo vallecano", "rayo vallecano de madrid"),
    ("valencia", "valencia cf"),
    ("sevilla", "sevilla fc"),
    ("villarreal", "villarreal cf"),
    ("inter", "internazionale", "internazionale milano", "fc internazionale milano"),
    ("genoa", "genoa cfc"),
    ("lecce", "us lecce"),
    ("atalanta", "atalanta bc"),
    ("torino", "torino fc"),
    ("cagliari", "cagliari calcio"),
    ("lazio", "ss lazio", "lazio roma"),
    ("hellas verona", "hellas verona fc", "verona"),
    ("ac milan", "milan"),
    ("roma", "as roma"),
    ("fiorentina", "acf fiorentina"),
    ("bologna", "bologna fc", "bologna fc 1909"),
    ("como", "como 1907"),
    ("empoli", "empoli fc"),
    ("napoli", "ssc napoli"),
    ("parma", "parma calcio 1913"),
    ("udinese", "udinese calcio"),
    ("monza", "ac monza"),
    ("venezia", "venezia fc"),
    ("juventus", "juventus fc"),
    ("heidenheim", "1 fc heidenheim", "1 fc heidenheim 1846"),
    ("mainz", "fsv mainz 05", "1 fsv mainz 05"),
    ("bayer leverkusen", "bayer 04 leverkusen"),
    ("borussia monchengladbach", "bor monchengladbach"),
    ("st pauli", "fc st pauli", "fc st pauli 1910"),
    ("elversberg", "sv elversberg", "sv 07 elversberg"),
    ("werder bremen", "sv werder bremen"),
    ("bochum", "vfl bochum", "vfl bochum 1848"),
    ("bayern munchen", "fc bayern munchen"),
    ("hoffenheim", "1899 hoffenheim", "tsg 1899 hoffenheim"),
    ("union berlin", "1 fc union berlin"),
    ("angers", "angers sco"),
    ("auxerre", "aj auxerre"),
    ("le havre", "le havre ac"),
    ("lens", "racing club de lens"),
    ("lille", "lille osc"),
    ("lyon", "olympique lyonnais"),
    ("marseille", "olympique de marseille"),
    ("monaco", "as monaco"),
    ("montpellier", "montpellier hsc"),
    ("nice", "ogc nice"),
    ("paris saint germain", "paris saint germain fc", "paris sg", "psg"),
    ("reims", "stade de reims"),
    ("rennes", "stade rennais fc 1901", "stade rennais"),
    ("saint etienne", "as saint etienne"),
    ("strasbourg", "rc strasbourg alsace"),
    ("toulouse", "toulouse fc"),
    ("metz", "fc metz"),
    ("nantes", "fc nantes"),
    ("brest", "stade brestois 29"),
    ("paris fc", "paris football club"),
]


def normalize_basic(name: Any) -> str:
    value = unicodedata.normalize("NFKD", str(name or ""))
    value = "".join(c for c in value if not unicodedata.combining(c))
    value = value.casefold()
    value = re.sub(r"[^a-z0-9 ]", " ", value)
    tokens = " ".join(value.split()).split()
    removable = {"fc", "afc", "cf", "sc"}
    while tokens and tokens[0] in removable:
        tokens.pop(0)
    while tokens and tokens[-1] in removable:
        tokens.pop()
    return " ".join(tokens)


ALIASES: dict[str, str] = {}
for group in ALIAS_GROUPS:
    canonical = normalize_basic(group[0])
    for alias in group:
        ALIASES[normalize_basic(alias)] = canonical


def normalize(name: Any) -> str:
    basic = normalize_basic(name)
    return ALIASES.get(basic, basic)


def parse_stat(raw: Any, status: Any, field: str) -> int | None:
    if status not in ALLOWED_STATUSES:
        raise ValueError(f"{field}: statut inconnu {status!r}")
    if status in {"null", "missing"}:
        if raw is not None and raw != "MISSING":
            raise ValueError(f"{field}: statut {status!r} incompatible avec {raw!r}")
        return None
    if raw is None or raw == "MISSING":
        raise ValueError(f"{field}: statut {status!r} mais valeur absente")
    if isinstance(raw, bool):
        raise ValueError(f"{field}: booléen non accepté comme statistique")
    try:
        numeric = float(raw)
    except (TypeError, ValueError) as error:
        raise ValueError(f"{field}: valeur non numérique {raw!r}") from error
    if not numeric.is_integer():
        raise ValueError(f"{field}: valeur non entière {raw!r}")
    number = int(numeric)
    if number < 0:
        raise ValueError(f"{field}: valeur négative {number}")
    if status == "zero" and number != 0:
        raise ValueError(f"{field}: statut zero mais valeur {number}")
    if status == "value" and number == 0:
        raise ValueError(f"{field}: statut value pour une valeur zéro")
    return number


def load_source(path: Path) -> tuple[list[dict[str, Any]], dict[int, dict[str, Any]]]:
    if not path.is_file():
        raise FileNotFoundError(f"Fichier historique introuvable : {path}")
    rows: list[dict[str, Any]] = []
    fixtures: dict[int, dict[str, Any]] = {}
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
            if (fixture_id, player_id) in seen:
                raise ValueError(f"Doublon fixture/joueur à la ligne {line_number}")
            seen.add((fixture_id, player_id))
            if not row.get("player_name"):
                raise ValueError(f"Nom joueur absent à la ligne {line_number}")
            try:
                fixture_date = datetime.fromisoformat(str(row["date"])).date()
            except (KeyError, TypeError, ValueError) as error:
                raise ValueError(f"Date invalide à la ligne {line_number}") from error
            meta = {
                "date": fixture_date,
                "competition": str(row["league"]).strip(),
                "home": str(row["home"]).strip(),
                "away": str(row["away"]).strip(),
            }
            previous = fixtures.setdefault(fixture_id, meta)
            if previous != meta:
                raise ValueError(f"Métadonnées contradictoires pour fixture {fixture_id}")
            raw_values = row.get("raw_values")
            statuses = row.get("field_status")
            if not isinstance(raw_values, dict) or not isinstance(statuses, dict):
                raise ValueError(f"raw_values/field_status invalides à la ligne {line_number}")
            parsed = {
                field: parse_stat(raw_values.get(field), statuses.get(field), field)
                for field in STAT_FIELDS
            }
            if "minutes" in row:
                top_level_minutes = row.get("minutes")
                try:
                    normalized_minutes = (
                        None if top_level_minutes is None else int(top_level_minutes)
                    )
                except (TypeError, ValueError) as error:
                    raise ValueError(
                        f"Minutes non entières à la ligne {line_number}"
                    ) from error
                if normalized_minutes != parsed["minutes"]:
                    raise ValueError(
                        f"Minutes contradictoires à la ligne {line_number}: "
                        f"minutes={top_level_minutes!r}, raw_values={raw_values.get('minutes')!r}"
                    )
            rows.append(row)
    return rows, fixtures


def map_fixtures(cursor, fixtures: dict[int, dict[str, Any]]) -> tuple[dict[int, dict[str, Any]], dict[int, Any]]:
    mapped: dict[int, dict[str, Any]] = {}
    missing: dict[int, Any] = {}
    for fixture_id, api in fixtures.items():
        cursor.execute(
            """
            SELECT m.id, m.home_team_id, ht.name, m.away_team_id, at.name
            FROM public.matches m
            JOIN public.teams ht ON ht.id = m.home_team_id
            JOIN public.teams at ON at.id = m.away_team_id
            WHERE m.match_date = %s
              AND LOWER(TRIM(m.competition)) = LOWER(TRIM(%s))
            """,
            (api["date"], api["competition"]),
        )
        candidates = cursor.fetchall()
        matches = [
            candidate for candidate in candidates
            if normalize(api["home"]) == normalize(candidate[2])
            and normalize(api["away"]) == normalize(candidate[4])
        ]
        if len(matches) == 1:
            db = matches[0]
            mapped[fixture_id] = {
                "match_id": db[0],
                "home_team_id": db[1],
                "home_name": db[2],
                "away_team_id": db[3],
                "away_name": db[4],
            }
        else:
            missing[fixture_id] = {
                "api": api,
                "candidate_count": len(matches),
                "candidates": matches,
            }
    return mapped, missing


def make_record(row: dict[str, Any], match: dict[str, Any]) -> dict[str, Any]:
    raw_values = row["raw_values"]
    statuses = row["field_status"]
    team_name = str(row.get("team") or "").strip()
    team_key = normalize(team_name)
    if team_key == normalize(match["home_name"]):
        team_id = match["home_team_id"]
    elif team_key == normalize(match["away_name"]):
        team_id = match["away_team_id"]
    else:
        raise ValueError(
            f"Équipe joueur {team_name!r} non rattachable au match "
            f"{match['home_name']} - {match['away_name']}"
        )
    stats = {
        field: parse_stat(raw_values.get(field), statuses.get(field), field)
        for field in STAT_FIELDS
    }
    return {
        "match_id": match["match_id"],
        "team_id": team_id,
        "provider": PROVIDER,
        "provider_fixture_id": int(row["fixture_id"]),
        "provider_player_id": int(row["player_id"]),
        "player_name": str(row["player_name"]).strip(),
        "team_name_snapshot": team_name or None,
        "position": row.get("position"),
        **stats,
        "raw_values": raw_values,
        "field_status": statuses,
        "raw_payload": row,
    }


DB_COLUMNS = (
    "match_id", "team_id", "provider", "provider_fixture_id",
    "provider_player_id", "player_name", "team_name_snapshot", "position",
    *STAT_FIELDS, "raw_values", "field_status", "raw_payload",
)


def core_counts(cursor) -> tuple[int, int, int]:
    cursor.execute(
        """
        SELECT
            (SELECT COUNT(*) FROM public.matches),
            (SELECT COUNT(*) FROM public.teams),
            (SELECT COUNT(*) FROM public.prediction_history)
        """
    )
    return tuple(cursor.fetchone())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", type=Path, default=DATA)
    parser.add_argument(
        "--exclude-fixture", type=int, action="append", default=[],
        help="ID API-Football d'un match non mappable à exclure explicitement (répétable).",
    )
    parser.add_argument(
        "--apply", action="store_true",
        help="Effectuer l'import. Sans cette option, le script est strictement en simulation.",
    )
    parser.add_argument(
        "--backup", type=Path,
        help="Chemin d'une sauvegarde PostgreSQL fraîche et vérifiée (obligatoire avec --apply).",
    )
    args = parser.parse_args()

    if args.apply:
        if not args.backup or not args.backup.is_file() or args.backup.stat().st_size <= 0:
            parser.error("--apply exige --backup vers un fichier de sauvegarde existant et non vide.")
    elif args.backup:
        print("INFO : --backup est ignoré en mode simulation.")

    os.environ["DATABASE_TARGET"] = "local"
    from src.database.postgres import connect_postgres, get_database_target

    if get_database_target() != "local":
        raise RuntimeError("Sécurité : la cible active n'est pas LOCAL.")

    rows, fixtures = load_source(args.file)
    print(f"Fichier : {args.file}")
    print(f"Observations valides : {len(rows)}")
    print(f"Fixtures uniques : {len(fixtures)}")

    from psycopg.types.json import Jsonb

    connection = connect_postgres()
    try:
        with connection.cursor() as cursor:
            if not args.apply:
                cursor.execute("SET TRANSACTION READ ONLY")

            cursor.execute(
                "SELECT current_database(), inet_server_addr()::text, inet_server_port()"
            )
            db_name, server, port = cursor.fetchone()
            if db_name != EXPECTED_DATABASE:
                raise RuntimeError(
                    f"Sécurité : base attendue {EXPECTED_DATABASE!r}, base connectée {db_name!r}."
                )
            print(f"Base vérifiée : {db_name} | serveur : {server}:{port}")

            cursor.execute(
                """
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = 'public'
                  AND table_name IN ('matches', 'teams', 'prediction_history',
                                     'player_match_stats')
                """
            )
            found = {item[0] for item in cursor.fetchall()}
            required = {"matches", "teams", "prediction_history", "player_match_stats"}
            if found != required:
                raise RuntimeError(f"Schéma incomplet : {sorted(found)}")

            before_core = core_counts(cursor)
            if args.apply:
                cursor.execute(
                    "LOCK TABLE public.player_match_stats IN SHARE ROW EXCLUSIVE MODE"
                )
            mapped, missing = map_fixtures(cursor, fixtures)
            requested_exclusions = set(args.exclude_fixture)
            unknown_exclusions = requested_exclusions - set(missing)
            if unknown_exclusions:
                raise RuntimeError(
                    "Exclusion refusée : ces fixtures ne sont pas non retrouvées : "
                    f"{sorted(unknown_exclusions)}"
                )
            unapproved = set(missing) - requested_exclusions
            if unapproved:
                details = [
                    f"{fid}: {missing[fid]['api']['home']} - {missing[fid]['api']['away']} "
                    f"({missing[fid]['api']['date']})"
                    for fid in sorted(unapproved)
                ]
                raise RuntimeError(
                    "Fixtures non mappées : aucune écriture autorisée. "
                    "Inspecter puis fournir --exclude-fixture explicitement si leur exclusion est validée. "
                    + " | ".join(details)
                )

            eligible_rows = [
                row for row in rows
                if int(row["fixture_id"]) not in requested_exclusions
            ]
            records = [
                make_record(row, mapped[int(row["fixture_id"])])
                for row in eligible_rows
            ]
            expected_keys = {
                (record["provider_fixture_id"], record["provider_player_id"])
                for record in records
            }
            if len(expected_keys) != len(records):
                raise RuntimeError("Doublon détecté après préparation des observations.")

            fixture_ids = sorted({record["provider_fixture_id"] for record in records})
            cursor.execute(
                """
                SELECT provider_fixture_id, provider_player_id, match_id, team_id,
                       player_name, team_name_snapshot, position,
                       minutes, goals, assists, total_shots, shots_on_target,
                       key_passes, total_passes, tackles,
                       raw_values, field_status, raw_payload
                FROM public.player_match_stats
                WHERE provider = %s AND provider_fixture_id = ANY(%s)
                """,
                (PROVIDER, fixture_ids),
            )
            existing_rows = cursor.fetchall()
            existing = {
                (item[0], item[1]): item[2:]
                for item in existing_rows
            }

            new_records = []
            already_present = 0
            for record in records:
                key = (record["provider_fixture_id"], record["provider_player_id"])
                old = existing.get(key)
                if old is None:
                    new_records.append(record)
                    continue
                expected = tuple(record[column] for column in (
                    "match_id", "team_id", "player_name", "team_name_snapshot",
                    "position", *STAT_FIELDS, "raw_values", "field_status", "raw_payload",
                ))
                if old != expected:
                    raise RuntimeError(
                        f"Conflit : l'observation {key} existe déjà avec un contenu différent. "
                        "Aucune donnée ne sera écrasée."
                    )
                already_present += 1

            excluded_rows = len(rows) - len(eligible_rows)
            print("\n========== SIMULATION DE L'IMPORT ==========")
            print(f"Observations à conserver : {len(eligible_rows)}")
            print(f"Observations déjà présentes et identiques : {already_present}")
            print(f"Nouvelles observations prévues : {len(new_records)}")
            print(f"Observations écartées par exclusion explicite : {excluded_rows}")
            print(f"Fixtures mappées : {len(mapped)}")
            print(f"Fixtures explicitement exclues : {len(requested_exclusions)}")
            print("Aucune ligne avec minutes NULL n'est supprimée.")
            print("Aucune valeur NULL n'est transformée en zéro.")

            if args.apply:
                placeholders = ", ".join(["%s"] * len(DB_COLUMNS))
                columns_sql = ", ".join(DB_COLUMNS)
                insert_sql = f"""
                    INSERT INTO public.player_match_stats ({columns_sql})
                    VALUES ({placeholders})
                    ON CONFLICT (provider, provider_fixture_id, provider_player_id)
                    DO NOTHING
                """
                values = []
                for record in new_records:
                    values.append(tuple(
                        Jsonb(record[column]) if column in {
                            "raw_values", "field_status", "raw_payload"
                        } else record[column]
                        for column in DB_COLUMNS
                    ))
                # executemany is parameterized and remains inside this transaction.
                if values:
                    cursor.executemany(insert_sql, values)

                cursor.execute(
                    """
                    SELECT COUNT(*)
                    FROM public.player_match_stats
                    WHERE provider = %s AND provider_fixture_id = ANY(%s)
                    """,
                    (PROVIDER, fixture_ids),
                )
                final_count = cursor.fetchone()[0]
                if final_count != len(records):
                    raise RuntimeError(
                        f"Vérification après insertion échouée : {final_count} lignes "
                        f"au lieu de {len(records)}."
                    )
                after_core = core_counts(cursor)
                if after_core != before_core:
                    raise RuntimeError(
                        f"Une table historique a changé : avant={before_core}, après={after_core}"
                    )
                connection.commit()
                print("\nIMPORT VALIDÉ ET COMMITÉ.")
                print(f"Observations présentes après import : {final_count}")
                print(f"Nouvelles observations ajoutées : {len(new_records)}")
                print("Volumes matches/teams/prediction_history inchangés.")
            else:
                connection.rollback()
                print("\nSIMULATION TERMINÉE : aucune donnée modifiée.")
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
