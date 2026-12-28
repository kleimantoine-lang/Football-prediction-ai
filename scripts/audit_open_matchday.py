"""Read-only audit of Open-Matchday CSV coverage against local PostgreSQL.

This first-stage tool never writes to the database. It downloads the five
2026/27 results/fixtures CSV pairs, validates their structure, resolves team
names against public.teams, and reports match overlap and ambiguities.
"""
from __future__ import annotations

import csv
import io
import re
import sys
from pathlib import Path

# Allow direct execution as `python scripts/audit_open_matchday.py`.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
import unicodedata
from collections import Counter
from datetime import date
from urllib.request import Request, urlopen

from src.database.postgres import postgres_connection

BASE_URL = (
    "https://raw.githubusercontent.com/oladeeayo/open-matchday/"
    "master/data"
)
COMPETITIONS = {
    "Premier League": "ENG_1_premier-league",
    "Liga": "ESP_1_la-liga",
    "Serie A": "ITA_1_serie-a",
    "Bundesliga": "GER_1_bundesliga",
    "Ligue 1": "FRA_1_ligue-1",
}
SEASON = "2627"
REQUIRED_RESULT_COLUMNS = {
    "date", "home", "away", "ft_home", "ft_away"
}
REQUIRED_FIXTURE_COLUMNS = {"date", "time", "home", "away"}


def normalize_team(value: str) -> str:
    value = unicodedata.normalize("NFKD", str(value or ""))
    value = "".join(char for char in value if not unicodedata.combining(char))
    value = value.casefold().replace("&", " and ")
    return re.sub(r"[^a-z0-9]+", "", value)


# Conservative aliases only. Extend this map after reviewing audit output.
TEAM_ALIASES = {
    # Premier League source names -> canonical PostgreSQL team names
    "arsenal": "arsenalfc",
    "astonvilla": "astonvillafc",
    "brentford": "brentfordfc",
    "chelsea": "chelseafc",
    "crystalpalace": "crystalpalacefc",
    "everton": "evertonfc",
    "fulham": "fulhamfc",
    "liverpool": "liverpoolfc",
    "sunderland": "sunderlandafc",
    "bournemouth": "afcbournemouth",
    "brighton": "brightonandhovealbionfc",
    "coventry": "coventrycityfc",
    "hull": "hullcity",
    "ipswich": "ipswichtownfc",
    "leeds": "leedsunitedfc",
    "mancity": "manchestercityfc",
    "manutd": "manchesterunitedfc",
    "newcastle": "newcastleunitedfc",
    "nottmforest": "nottinghamforestfc",
    "spurs": "tottenhamhotspurfc",
    # Spain
    "atleticodemadrid": "atleticomadrid",
    "celta": "rccelta",
    "racingclub": "realracingclubdesantander",
    "rracingclub": "realracingclubdesantander",
    "rcdeportivo": "rcdeportivolacoruna",
    "realmadrid": "realmadridcf",
    "athleticclub": "athleticclub",
    # Italy
    "bologna": "bolognafc",
    "cagliari": "cagliaricalcio",
    "juventus": "juventusfc",
    "lecce": "uslecce",
    "sassuolo": "ussassuolocalcio",
    "udinese": "udinesecalcio",
    "como": "como1907",
    "fiorentina": "acffiorentina",
    "frosinone": "frosinonecalcio",
    "genoa": "genoacfc",
    "internazionale": "fcinternazionalemilano",
    "inter": "fcinternazionalemilano",
    "lazio": "sslazio",
    "milan": "acmilan",
    "monza": "acmonza",
    "napoli": "sscnapoli",
    "parma": "parmacalcio1913",
    "roma": "asroma",
    "torino": "torinofc",
    "venezia": "veneziafc",
    # Germany
    "tsghoffenheim": "tsg1899hoffenheim",
    # France
    "asmonaco": "asmonacofc",
    "havreathleticclub": "lehavreac",
    "estactroyes": "estroyesac",
    "losclille": "lilleosc",
    "rclens": "racingclubdelens",
    "staderennais": "staderennaisfc1901",
    "staderennaisfc": "staderennaisfc1901",
    "parissaintgermain": "parissaintgermainfc",
}


def canonical_team(value: str) -> str:
    key = normalize_team(value)
    return TEAM_ALIASES.get(key, key)


def download_csv(url: str) -> list[dict[str, str]]:
    request = Request(url, headers={"User-Agent": "FootballPredictionAI/1.0"})
    with urlopen(request, timeout=40) as response:
        payload = response.read().decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(payload))
    if not reader.fieldnames:
        raise RuntimeError(f"CSV vide ou sans en-tête : {url}")
    return list(reader)


def load_team_index(cursor) -> dict[str, list[tuple[int, str]]]:
    cursor.execute("SELECT id, name FROM public.teams ORDER BY name")
    index: dict[str, list[tuple[int, str]]] = {}
    for team_id, name in cursor.fetchall():
        # Index database names by their own normalized spelling. Do not apply
        # source aliases here: doing so can collapse distinct historical team
        # IDs (e.g. "Inter" and "FC Internazionale Milano") into one key.
        index.setdefault(normalize_team(name), []).append((int(team_id), str(name)))
    return index


def resolve_team(name: str, index):
    return index.get(canonical_team(name), [])


def main() -> int:
    totals = Counter()
    unmapped = Counter()
    report_lines = []
    with postgres_connection() as connection:
        with connection.cursor() as cursor:
            team_index = load_team_index(cursor)
            cursor.execute(
                """
                SELECT id, competition, match_date, home_team_id, away_team_id,
                       home_goals, away_goals, status
                FROM public.matches
                """
            )
            db_matches = cursor.fetchall()

    # Build an index without changing any local data.
    match_index = {}
    for row in db_matches:
        match_id, competition, match_date, home_id, away_id, hg, ag, status = row
        key = (str(competition), int(home_id), int(away_id))
        match_index.setdefault(key, []).append(
            (int(match_id), match_date, hg, ag, str(status or ""))
        )

    print("AUDIT OPEN-MATCHDAY 2026/27 — MODE STRICTEMENT LECTURE SEULE")
    print(f"Équipes PostgreSQL : {sum(map(len, team_index.values()))}")
    print(f"Matchs PostgreSQL : {len(db_matches)}")
    print("Compétitions PostgreSQL :", ", ".join(sorted({str(row[1]) for row in db_matches})))
    print("Noms équipes PostgreSQL :", " | ".join(sorted({name for values in team_index.values() for _, name in values})))

    for competition, folder in COMPETITIONS.items():
        print(f"\n=== {competition} ===")
        for kind, required in (
            ("results", REQUIRED_RESULT_COLUMNS),
            ("fixtures", REQUIRED_FIXTURE_COLUMNS),
        ):
            url = f"{BASE_URL}/{folder}/{kind}_{SEASON}.csv"
            try:
                rows = download_csv(url)
            except Exception as error:
                print(f"{kind}: ERREUR téléchargement : {error}")
                totals[f"{kind}_download_errors"] += 1
                continue

            if not rows:
                print(f"{kind}: fichier vide")
                totals[f"{kind}_empty"] += 1
                continue

            missing_columns = required - set(rows[0].keys())
            if missing_columns:
                print(f"{kind}: colonnes manquantes : {sorted(missing_columns)}")
                totals[f"{kind}_invalid"] += 1
                continue

            matched = 0
            both_mapped = 0
            ambiguous = 0
            invalid = 0
            missing_diagnostics = []
            for row in rows:
                try:
                    match_date = date.fromisoformat(row["date"])
                except (TypeError, ValueError):
                    invalid += 1
                    continue

                home_matches = resolve_team(row["home"], team_index)
                away_matches = resolve_team(row["away"], team_index)
                if len(home_matches) != 1:
                    unmapped[(competition, row["home"])] += 1
                    continue
                if len(away_matches) != 1:
                    unmapped[(competition, row["away"])] += 1
                    continue

                both_mapped += 1
                home_id = home_matches[0][0]
                away_id = away_matches[0][0]
                key = (competition, home_id, away_id)
                all_pair_matches = match_index.get(key, [])
                candidates = [
                    item for item in all_pair_matches
                    if abs((item[1] - match_date).days) <= 2
                ]
                if len(candidates) == 1:
                    matched += 1
                elif len(candidates) > 1:
                    ambiguous += 1
                    missing_diagnostics.append(
                        (match_date, row, "AMBIGU — plusieurs matchs à ±2 jours", candidates)
                    )
                else:
                    if all_pair_matches:
                        closest = min(
                            all_pair_matches,
                            key=lambda item: abs((item[1] - match_date).days),
                        )
                        missing_diagnostics.append(
                            (match_date, row, "DATE DIFFÉRENTE", [closest])
                        )
                    else:
                        missing_diagnostics.append(
                            (match_date, row, "ABSENT DE POSTGRESQL", [])
                        )

            if missing_diagnostics:
                print(f"\\nDÉTAIL DES MATCHS NON RAPPROCHÉS — {competition} / {kind}")
                for source_date, source_row, reason, db_candidates in missing_diagnostics:
                    print(
                        f"- {source_date} | {source_row['home']} - {source_row['away']} "
                        f"| {reason}"
                    )
                    for candidate in db_candidates:
                        db_id, db_date, hg, ag, status = candidate
                        delta = (db_date - source_date).days
                        print(
                            f"    PostgreSQL id={db_id} date={db_date} "
                            f"écart={delta:+d} jour(s) statut={status} "
                            f"score={hg}-{ag}"
                        )

            totals[f"{kind}_rows"] += len(rows)
            totals[f"{kind}_mapped"] += both_mapped
            totals[f"{kind}_matched"] += matched
            totals[f"{kind}_ambiguous"] += ambiguous
            totals[f"{kind}_invalid"] += invalid
            print(
                f"{kind}: {len(rows)} lignes | équipes mappées "
                f"{both_mapped}/{len(rows)} | correspondance DB "
                f"{matched} | ambiguës {ambiguous} | dates invalides {invalid}"
            )

    if unmapped:
        print("\nÉQUIPES NON RAPPROCHÉES (toutes les équipes distinctes)")
        for (competition, name), count in sorted(unmapped.items()):
            print(f"- {competition} | {name} | {count} occurrence(s)")

    print("\nBILAN")
    for key in sorted(totals):
        print(f"- {key}: {totals[key]}")
    print("\nAUCUNE DONNÉE N'A ÉTÉ MODIFIÉE.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        print(f"ERREUR AUDIT : {error}", file=sys.stderr)
        raise
