#!/usr/bin/env python3
"""Read-only mapping audit from API-Football player rows to local PostgreSQL matches.

Exports a CSV/JSON manifest for uniquely mapped fixtures. No database writes.
The two known playoff fixtures can be excluded explicitly with --exclude-playoffs.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.database.postgres import postgres_connection

DATA = ROOT / "data" / "player_data_audit" / "player_match_stats.jsonl"
OUTPUT_DIR = ROOT / "data" / "player_event_audit"
CSV_OUT = OUTPUT_DIR / "fixture_match_mapping.csv"
JSON_OUT = OUTPUT_DIR / "fixture_match_mapping.json"

# Les clés et valeurs sont normalisées par normalize_basic().
ALIAS_GROUPS = [
    # Premier League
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

    # Liga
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

    # Serie A
    ("inter", "internazionale", "internazionale milano",
     "fc internazionale milano"),
    ("genoa", "genoa cfc"),
    ("lecce", "us lecce"),
    ("atalanta", "atalanta bc"),
    ("torino", "torino fc"),
    ("cagliari", "cagliari calcio"),
    ("lazio", "ss lazio", "lazio roma"),
    ("hellas verona", "hellas verona fc"),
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

    # Bundesliga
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

    # Ligue 1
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
    ("paris saint germain", "paris saint germain fc",
     "paris sg", "psg"),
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

def normalize_basic(name):
    name = unicodedata.normalize("NFKD", str(name))
    name = "".join(c for c in name if not unicodedata.combining(c))
    name = name.casefold()
    name = re.sub(r"[^a-z0-9 ]", " ", name)
    name = " ".join(name.split())

    # Retire uniquement les préfixes/suffixes courants.
    tokens = name.split()
    removable = {"fc", "afc", "cf", "sc"}

    while tokens and tokens[0] in removable:
        tokens.pop(0)

    while tokens and tokens[-1] in removable:
        tokens.pop()

    return " ".join(tokens)

ALIASES = {}
for group in ALIAS_GROUPS:
    canonical = normalize_basic(group[0])
    for name in group:
        ALIASES[normalize_basic(name)] = canonical

def normalize(name):
    basic = normalize_basic(name)
    return ALIASES.get(basic, basic)



def load_fixtures() -> dict[int, dict[str, Any]]:
    if not DATA.exists():
        raise FileNotFoundError(f"Fichier absent : {DATA}")
    fixtures: dict[int, dict[str, Any]] = {}
    with DATA.open(encoding="utf-8") as handle:
        for line_no, line in enumerate(handle, 1):
            if not line.strip():
                continue
            row = json.loads(line)
            fixture_id = int(row["fixture_id"])
            current = {
                "fixture_id": fixture_id,
                "date": datetime.fromisoformat(row["date"]).date().isoformat(),
                "competition": row["league"],
                "api_home": row["home"],
                "api_away": row["away"],
            }
            previous = fixtures.setdefault(fixture_id, current)
            if previous != current:
                raise ValueError(f"Métadonnées incohérentes pour fixture {fixture_id}, ligne {line_no}")
    return fixtures


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exclude-playoffs", action="store_true",
                        help="Exclure les deux matchs de barrages précédemment identifiés.")
    parser.add_argument("--dry-run", action="store_true",
                        help="Afficher les contrôles sans écrire les exports.")
    args = parser.parse_args()

    fixtures = load_fixtures()
    exact: list[dict[str, Any]] = []
    aliases: list[dict[str, Any]] = []
    ambiguous: list[dict[str, Any]] = []
    missing: list[dict[str, Any]] = []

    with postgres_connection() as conn:
        with conn.cursor() as cur:
            for fixture_id, api in fixtures.items():
                cur.execute("""
                    SELECT m.id, ht.name, at.name
                    FROM matches m
                    JOIN teams ht ON ht.id = m.home_team_id
                    JOIN teams at ON at.id = m.away_team_id
                    WHERE m.match_date = %s
                      AND LOWER(TRIM(m.competition)) = LOWER(TRIM(%s))
                """, (datetime.fromisoformat(api["date"]).date(), api["competition"]))
                candidates = cur.fetchall()
                scored = [
                    (db_id, db_home, db_away)
                    for db_id, db_home, db_away in candidates
                    if normalize(api["api_home"]) == normalize(db_home)
                    and normalize(api["api_away"]) == normalize(db_away)
                ]

                row = {
                    **api,
                    "postgres_match_id": scored[0][0] if len(scored) == 1 else None,
                    "postgres_home": scored[0][1] if len(scored) == 1 else None,
                    "postgres_away": scored[0][2] if len(scored) == 1 else None,
                }
                if len(scored) == 1:
                    if (normalize_basic(api["api_home"]) == normalize_basic(scored[0][1])
                            and normalize_basic(api["api_away"]) == normalize_basic(scored[0][2])):
                        row["mapping_type"] = "exact"
                        exact.append(row)
                    else:
                        row["mapping_type"] = "alias"
                        aliases.append(row)
                elif len(scored) > 1:
                    row["mapping_type"] = "ambiguous"
                    row["candidate_match_ids"] = [c[0] for c in scored]
                    ambiguous.append(row)
                else:
                    row["mapping_type"] = "missing"
                    missing.append(row)

    matches = exact + aliases
    match_ids = [r["postgres_match_id"] for r in matches]
    fixture_ids = [r["fixture_id"] for r in matches]
    duplicate_match_ids = sorted({x for x in match_ids if match_ids.count(x) > 1})
    duplicate_fixture_ids = sorted({x for x in fixture_ids if fixture_ids.count(x) > 1})

    known_missing = {1375863, 1375858}  # SV Elversberg-Heidenheim (2025-05-26) and Metz-Reims (2025-05-21) playoffs
    excluded = []
    unresolved_missing = []
    for row in missing:
        if args.exclude_playoffs and row["fixture_id"] in known_missing:
            row["mapping_type"] = "excluded_playoff"
            row["exclusion_reason"] = "playoff_not_in_regular_league_schedule"
            excluded.append(row)
        else:
            unresolved_missing.append(row)

    if missing:
        print("\\nDÉTAIL DES FIXTURES NON RETROUVÉES :")
        for row in missing:
            print(
                f"  fixture_id={row['fixture_id']} | date={row['date']} | "
                f"competition={row['competition']} | "
                f"{row['api_home']} - {row['api_away']}"
            )

    print("\n========== BILAN ==========")
    print(f"Fixtures API uniques : {len(fixtures)}")
    print(f"Correspondances exactes : {len(exact)}")
    print(f"Correspondances alias : {len(aliases)}")
    print(f"Ambiguës : {len(ambiguous)}")
    print(f"Exclues (barrages) : {len(excluded)}")
    print(f"Non retrouvées non résolues : {len(unresolved_missing)}")
    print(f"Match IDs dupliqués : {duplicate_match_ids}")
    print(f"Fixture IDs dupliqués : {duplicate_fixture_ids}")

    validation_errors = []
    if len(fixtures) != 250:
        validation_errors.append(f"expected_250_fixtures_got_{len(fixtures)}")
    if len(matches) != 248:
        validation_errors.append(f"expected_248_matches_got_{len(matches)}")
    if len(ambiguous) != 0:
        validation_errors.append(f"ambiguous_matches_{len(ambiguous)}")
    if args.exclude_playoffs and len(excluded) != 2:
        validation_errors.append(f"expected_2_playoff_exclusions_got_{len(excluded)}")
    if args.exclude_playoffs and unresolved_missing:
        validation_errors.append(f"unresolved_missing_{len(unresolved_missing)}")
    if duplicate_match_ids:
        validation_errors.append("duplicate_postgres_match_ids")
    if duplicate_fixture_ids:
        validation_errors.append("duplicate_api_fixture_ids")

    if validation_errors:
        print("VALIDATION ÉCHOUÉE :", "; ".join(validation_errors))
        return 2

    export_rows = matches + excluded
    export_rows.sort(key=lambda r: (r["date"], r["fixture_id"]))
    summary = {
        "source_file": "data/player_data_audit/player_match_stats.jsonl",
        "fixtures_total": len(fixtures),
        "mapped_exact": len(exact),
        "mapped_alias": len(aliases),
        "mapped_total": len(matches),
        "excluded_playoffs": len(excluded),
        "ambiguous": len(ambiguous),
        "unresolved_missing": len(unresolved_missing),
        "unique_postgres_match_ids": len(set(match_ids)),
        "unique_api_fixture_ids": len(set(fixture_ids)),
        "database_modified": False,
        "rows": export_rows,
    }

    if not args.dry_run:
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        JSON_OUT.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        columns = [
            "fixture_id", "postgres_match_id", "date", "competition",
            "api_home", "api_away", "postgres_home", "postgres_away",
            "mapping_type", "exclusion_reason",
        ]
        with CSV_OUT.open("w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(export_rows)
        print(f"Export JSON : {JSON_OUT}")
        print(f"Export CSV  : {CSV_OUT}")
    else:
        print("Mode dry-run : aucun fichier exporté.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
