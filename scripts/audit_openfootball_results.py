"""Read-only audit of past scheduled matches against OpenFootball source files."""
import json
import urllib.request
from datetime import date
from pathlib import Path
import sys

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR))

from src.database.postgres import postgres_connection

BASE_URL = "https://raw.githubusercontent.com/openfootball/football.json/master"
LEAGUES = {
    "Premier League": ("en.1.json", "Angleterre"),
    "Liga": ("es.1.json", "Espagne"),
    "Serie A": ("it.1.json", "Italie"),
    "Bundesliga": ("de.1.json", "Allemagne"),
    "Ligue 1": ("fr.1.json", "France"),
}


def season_labels(today=None):
    today = today or date.today()
    start_year = today.year if today.month >= 7 else today.year - 1
    current = f"{start_year}-{str(start_year + 1)[-2:]}"
    previous = f"{start_year - 1}-{str(start_year)[-2:]}"
    return [previous, current]


def fetch_matches(season, filename):
    url = f"{BASE_URL}/{season}/{filename}"
    request = urllib.request.Request(
        url, headers={"User-Agent": "FootballPredictionAI-read-only-audit/1.0"}
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        payload = json.loads(response.read().decode("utf-8-sig"))
    return payload.get("matches", [])


def full_time_score(match):
    score = match.get("score")
    if isinstance(score, dict):
        score = score.get("ft")
    if isinstance(score, list) and len(score) >= 2:
        home, away = score[0], score[1]
        if isinstance(home, int) and isinstance(away, int):
            return home, away
    return None


def main():
    today = date.today()
    seasons = season_labels(today)
    source_index = {}
    print(f"Audit en lecture seule — date locale : {today}")
    print("Saisons analysées :", ", ".join(seasons))

    for competition, (filename, _country) in LEAGUES.items():
        for season in seasons:
            try:
                matches = fetch_matches(season, filename)
            except Exception as error:
                print(f"[SOURCE INDISPONIBLE] {competition} {season}: {type(error).__name__}: {error}")
                continue

            past = [m for m in matches if m.get("date") and m["date"] < today.isoformat()]
            past_scored = sum(full_time_score(m) is not None for m in past)
            source_index[competition, season] = {
                (m.get("date"), m.get("team1"), m.get("team2")): full_time_score(m)
                for m in matches
                if m.get("date") and m.get("team1") and m.get("team2")
            }
            print(
                f"[SOURCE] {competition:15} {season}: "
                f"{len(matches):4} matchs | passés: {len(past):4} | "
                f"passés avec score: {past_scored:4} | "
                f"passés sans score: {len(past) - past_scored:4}"
            )

    with postgres_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT m.id, m.match_date, m.competition,
                       home.name, away.name
                FROM public.matches AS m
                JOIN public.teams AS home ON home.id = m.home_team_id
                JOIN public.teams AS away ON away.id = m.away_team_id
                WHERE m.status = 'scheduled'
                  AND m.match_date < CURRENT_DATE
                  AND m.home_goals IS NULL
                  AND m.away_goals IS NULL
                ORDER BY m.match_date DESC, m.competition, m.id
                """
            )
            database_rows = cursor.fetchall()

    exact_found = 0
    source_has_score = 0
    source_no_score = 0
    source_missing = 0
    examples = []

    for match_id, match_date, competition, home, away in database_rows:
        key = (match_date.isoformat(), home, away)
        found = False
        score = None
        for season in seasons:
            index = source_index.get((competition, season))
            if index is not None and key in index:
                found = True
                score = index[key]
                break

        if found:
            exact_found += 1
            if score is None:
                source_no_score += 1
                category = "SOURCE_SANS_SCORE"
            else:
                source_has_score += 1
                category = f"SOURCE_SCORE_{score[0]}-{score[1]}"
        else:
            source_missing += 1
            category = "ABSENT_DES_FICHIERS"

        if len(examples) < 30:
            examples.append(
                f"{match_date} | {competition} | {home} - {away} "
                f"| id={match_id} | {category}"
            )

    print("\n=== COMPARAISON AVEC LES MATCHS PROGRAMMÉS PASSÉS EN BASE ===")
    print(f"Total examiné                 : {len(database_rows)}")
    print(f"Match exact trouvé en source  : {exact_found}")
    print(f"Source avec score final       : {source_has_score}")
    print(f"Source sans score final       : {source_no_score}")
    print(f"Match absent des fichiers     : {source_missing}")
    print("\n=== EXEMPLES (30 MAXIMUM) ===")
    for line in examples:
        print(line)

    print("\nAudit terminé : aucune donnée PostgreSQL n'a été modifiée.")


if __name__ == "__main__":
    main()
