"""Import completed historical Ligue 1 matches from OpenFootball into local PostgreSQL.

Dry-run by default. Pass --apply to write to the database.
Imports seasons 2016-17 through 2024-25, within the model training date window.
"""
from __future__ import annotations

import argparse
import json
import urllib.error
import urllib.request
from collections import Counter
from datetime import date
from pathlib import Path
import sys

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR))

from src.database.postgres import postgres_connection

BASE_URL = "https://raw.githubusercontent.com/openfootball/football.json/master"
COMPETITION = "Ligue 1"
COUNTRY = "France"
SEASONS = [f"{year}-{str(year + 1)[-2:]}" for year in range(2016, 2025)]
DATE_START = date(2016, 7, 1)
DATE_END = date(2025, 7, 1)

# OpenFootball utilise parfois des variantes de noms différentes de notre
# référentiel PostgreSQL local. On réutilise les fiches existantes pour éviter les doublons.
TEAM_NAME_ALIASES = {
    "AS Monaco": "AS Monaco FC",
    "ESTAC Troyes": "ES Troyes AC",
    "Olympique Marseille": "Olympique de Marseille",
    "Paris Saint-Germain": "Paris Saint-Germain FC",
    "RC Lens": "Racing Club de Lens",
    "RC Strasbourg": "RC Strasbourg Alsace",
    "Stade Rennais": "Stade Rennais FC 1901",
}


def canonical_team_name(team_name: str) -> str:
    return TEAM_NAME_ALIASES.get(team_name, team_name)


def fetch_season(season: str) -> list[dict]:
    url = f"{BASE_URL}/{season}/fr.1.json"
    request = urllib.request.Request(
        url, headers={"User-Agent": "FootballPredictionAI/1.0"}
    )
    with urllib.request.urlopen(request, timeout=45) as response:
        payload = json.loads(response.read().decode("utf-8-sig"))
    matches = payload.get("matches")
    if not isinstance(matches, list):
        raise ValueError(f"Format inattendu pour la saison {season}")
    return matches


def parse_finished_match(match: dict):
    match_date = match.get("date")
    home = match.get("team1")
    away = match.get("team2")
    score = match.get("score")
    if isinstance(score, dict):
        score = score.get("ft")
    if (
        not match_date
        or not home
        or not away
        or not isinstance(score, list)
        or len(score) < 2
        or not isinstance(score[0], int)
        or not isinstance(score[1], int)
        or score[0] < 0
        or score[1] < 0
    ):
        return None

    try:
        parsed_date = date.fromisoformat(match_date)
    except (TypeError, ValueError):
        return None

    if not DATE_START <= parsed_date < DATE_END:
        return None

    return parsed_date, home.strip(), away.strip(), score[0], score[1]


def get_team_id(cursor, team_name: str) -> int:
    team_name = canonical_team_name(team_name)
    cursor.execute(
        """
        SELECT id FROM public.teams
        WHERE name = %s AND country = %s
        ORDER BY id LIMIT 1
        """,
        (team_name, COUNTRY),
    )
    row = cursor.fetchone()
    if row:
        return row[0]

    cursor.execute(
        """
        INSERT INTO public.teams (name, country)
        VALUES (%s, %s)
        RETURNING id
        """,
        (team_name, COUNTRY),
    )
    return cursor.fetchone()[0]


def inspect_database(cursor, parsed_matches):
    existing = 0
    missing_teams = set()
    seen = set()
    duplicate_in_source = 0

    for match_date, home, away, home_goals, away_goals in parsed_matches:
        key = (match_date, home, away)
        if key in seen:
            duplicate_in_source += 1
            continue
        seen.add(key)

        cursor.execute(
            """
            SELECT id FROM public.teams
            WHERE name = %s AND country = %s
            ORDER BY id LIMIT 1
            """,
            (canonical_team_name(home), COUNTRY),
        )
        home_row = cursor.fetchone()
        cursor.execute(
            """
            SELECT id FROM public.teams
            WHERE name = %s AND country = %s
            ORDER BY id LIMIT 1
            """,
            (canonical_team_name(away), COUNTRY),
        )
        away_row = cursor.fetchone()

        if not home_row:
            missing_teams.add(canonical_team_name(home))
        if not away_row:
            missing_teams.add(canonical_team_name(away))

        if home_row and away_row:
            cursor.execute(
                """
                SELECT 1 FROM public.matches
                WHERE competition = %s AND match_date = %s
                  AND home_team_id = %s AND away_team_id = %s
                LIMIT 1
                """,
                (COMPETITION, match_date, home_row[0], away_row[0]),
            )
            if cursor.fetchone():
                existing += 1

    return existing, missing_teams, duplicate_in_source


def main():
    parser = argparse.ArgumentParser(
        description="Import historique Ligue 1 vers Supabase (dry-run par défaut)."
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Confirme l'insertion des matchs et équipes dans Supabase.",
    )
    args = parser.parse_args()

    season_stats = []
    parsed_matches = []
    source_errors = []

    print("IMPORT HISTORIQUE LIGUE 1 — OPENFOOTBALL")
    print(f"Période : {DATE_START} au {DATE_END} (date de fin exclue)")
    print(f"Mode : {'IMPORT RÉEL' if args.apply else 'SIMULATION — aucune écriture'}")
    print("-" * 65)

    for season in SEASONS:
        try:
            raw_matches = fetch_season(season)
        except urllib.error.HTTPError as error:
            source_errors.append((season, f"HTTP {error.code}"))
            print(f"[ERREUR] {season} : HTTP {error.code}")
            continue
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, ValueError) as error:
            source_errors.append((season, str(error)))
            print(f"[ERREUR] {season} : {error}")
            continue

        completed = []
        missing_score = 0
        for match in raw_matches:
            parsed = parse_finished_match(match)
            if parsed is None:
                missing_score += 1
            else:
                completed.append(parsed)
                parsed_matches.append(parsed)

        season_stats.append((season, len(raw_matches), len(completed), missing_score))
        print(
            f"{season} : {len(raw_matches)} rencontres source | "
            f"{len(completed)} avec score final | {missing_score} sans score exploitable"
        )

    if not parsed_matches:
        raise RuntimeError("Aucun résultat historique exploitable n'a été récupéré.")

    with postgres_connection() as connection:
        with connection.cursor() as cursor:
            existing, missing_teams, duplicate_in_source = inspect_database(
                cursor, parsed_matches
            )

            print("\nCONTRÔLES AVANT IMPORT")
            print(f"Matchs avec score final récupérés : {len(parsed_matches)}")
            print(f"Matchs déjà présents (correspondance exacte) : {existing}")
            print(f"Doublons internes à la source : {duplicate_in_source}")
            print(f"Équipes historiques à créer si nécessaire : {len(missing_teams)}")
            if missing_teams:
                print("Noms d'équipes à ajouter : " + ", ".join(sorted(missing_teams)))
            if source_errors:
                print(f"Saisons indisponibles : {len(source_errors)}")

            if not args.apply:
                print("\nSIMULATION TERMINÉE — aucune donnée n'a été modifiée.")
                print("Si le bilan est cohérent, relance avec --apply pour importer.")
                return

            inserted = 0
            unchanged = 0
            seen = set()

            for match_date, home, away, home_goals, away_goals in parsed_matches:
                key = (match_date, home, away)
                if key in seen:
                    unchanged += 1
                    continue
                seen.add(key)

                home_id = get_team_id(cursor, home)
                away_id = get_team_id(cursor, away)

                cursor.execute(
                    """
                    SELECT 1 FROM public.matches
                    WHERE competition = %s AND match_date = %s
                      AND home_team_id = %s AND away_team_id = %s
                    LIMIT 1
                    """,
                    (COMPETITION, match_date, home_id, away_id),
                )
                if cursor.fetchone():
                    unchanged += 1
                    continue

                cursor.execute(
                    """
                    INSERT INTO public.matches (
                        competition, match_date, home_team_id, away_team_id,
                        home_goals, away_goals, status
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, 'finished')
                    """,
                    (
                        COMPETITION, match_date, home_id, away_id,
                        home_goals, away_goals,
                    ),
                )
                inserted += 1

            connection.commit()
            print("\nIMPORT TERMINÉ")
            print(f"Nouveaux matchs ajoutés : {inserted}")
            print(f"Matchs déjà présents / doublons ignorés : {unchanged}")
            print(f"Équipes françaises présentes après import : vérification à effectuer")


if __name__ == "__main__":
    main()
