"""Read-only comparison of local fixtures with API-Football.

The script never inserts, updates or deletes business data. API calls are still
reserved in the shared quota ledger by src.api.football.api_get().
Set API_FOOTBALL_KEY before running. The default season is the current
July-June season (e.g. 2026 for 2026-27).
"""
from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import sys
import time
import unicodedata
from collections import defaultdict
from datetime import date
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR))

from src.api.football import api_get
from src.database.postgres import postgres_connection

LEAGUES = {
    "Premier League": 39,
    "Liga": 140,
    "Serie A": 135,
    "Bundesliga": 78,
    "Ligue 1": 61,
}


def current_season(today: date | None = None) -> int:
    today = today or date.today()
    return today.year if today.month >= 7 else today.year - 1


NAME_SUFFIX_TOKENS = {"fc", "cf", "afc", "sc", "ac", "as", "club", "football", "futbol", "calcio"}


def normalize_name(value: str | None) -> str:
    """Normalize club names while ignoring common legal/football suffixes."""
    value = unicodedata.normalize("NFKD", value or "")
    value = "".join(char for char in value if not unicodedata.combining(char))
    tokens = re.findall(r"[a-z0-9]+", value.casefold())
    tokens = [token for token in tokens if token not in NAME_SUFFIX_TOKENS]
    return "".join(tokens)


def load_local_matches(start_date: date, end_date: date):
    with postgres_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION READ ONLY")
            cursor.execute(
                """
                SELECT m.id, m.competition, m.match_date,
                       home.name, away.name, m.status,
                       m.home_goals, m.away_goals
                FROM public.matches AS m
                JOIN public.teams AS home ON home.id = m.home_team_id
                JOIN public.teams AS away ON away.id = m.away_team_id
                WHERE m.match_date BETWEEN %s AND %s
                  AND m.competition = ANY(%s)
                ORDER BY m.match_date, m.competition, home.name
                """,
                (start_date, end_date, list(LEAGUES)),
            )
            rows = cursor.fetchall()
            connection.rollback()
    return rows


def fetch_api_fixtures(api_key: str, season: int):
    fixtures = []
    for index, (competition, league_id) in enumerate(LEAGUES.items()):
        # Stay below the shared quota manager's rolling 8-requests/60s guard.
        if index:
            time.sleep(8.6)
        payload = api_get(
            "fixtures",
            {"league": league_id, "season": season},
            api_key,
        )
        response = payload.get("response")
        if not isinstance(response, list):
            raise RuntimeError(
                f"Réponse API invalide pour {competition} saison {season}."
            )
        for item in response:
            fixture = item.get("fixture") or {}
            teams = item.get("teams") or {}
            home = teams.get("home") or {}
            away = teams.get("away") or {}
            fixture_date = fixture.get("date")
            fixture_id = fixture.get("id")
            if not fixture_date or not fixture_id or not home.get("name") or not away.get("name"):
                continue
            fixtures.append({
                "fixture_id": int(fixture_id),
                "competition": competition,
                "match_date": date.fromisoformat(fixture_date[:10]),
                "home_name": str(home["name"]),
                "away_name": str(away["name"]),
                "home_api_id": home.get("id"),
                "away_api_id": away.get("id"),
                "status": (fixture.get("status") or {}).get("short"),
                "home_goals": (item.get("goals") or {}).get("home"),
                "away_goals": (item.get("goals") or {}).get("away"),
            })
    return fixtures


def match_fixtures(fixtures: list[dict], local_rows: list[tuple]):
    """Match one season's API fixtures to local rows without writing business data."""
    local_by_day = defaultdict(list)
    for row in local_rows:
        match_id, competition, match_date, home, away, status, home_goals, away_goals = row
        local_by_day[(competition, match_date)].append({
            "match_id": match_id, "home": home, "away": away,
            "home_norm": normalize_name(home), "away_norm": normalize_name(away),
            "status": status, "home_goals": home_goals, "away_goals": away_goals,
        })
    exact, ambiguous, unmatched = [], [], []
    for fixture in fixtures:
        candidates = local_by_day.get((fixture["competition"], fixture["match_date"]), [])
        home_norm = normalize_name(fixture["home_name"])
        away_norm = normalize_name(fixture["away_name"])
        matches = [row for row in candidates if row["home_norm"] == home_norm and row["away_norm"] == away_norm]
        if len(matches) == 1:
            exact.append({**fixture, "local_match_id": matches[0]["match_id"], "local_status": matches[0]["status"], "local_score": [matches[0]["home_goals"], matches[0]["away_goals"]]})
        elif len(matches) > 1:
            ambiguous.append({**fixture, "local_match_ids": [row["match_id"] for row in matches]})
        else:
            suggestions = []
            for row in candidates:
                score = difflib.SequenceMatcher(None, home_norm + "|" + away_norm, row["home_norm"] + "|" + row["away_norm"]).ratio()
                suggestions.append({"match_id": row["match_id"], "home": row["home"], "away": row["away"], "similarity": round(score, 3)})
            suggestions.sort(key=lambda item: item["similarity"], reverse=True)
            unmatched.append({**fixture, "same_day_local_candidates": suggestions[:3]})
    return exact, ambiguous, unmatched

def is_season_access_error(error: Exception) -> bool:
    """Only treat an explicit plan/season restriction as a skippable season."""
    message = str(error).casefold()
    return (("free plans" in message and "season" in message) or ("try from 2022 to 2024" in message))

def main() -> int:
    parser = argparse.ArgumentParser(description="Compare les fixtures locales et API-Football sans modifier les données métier.")
    parser.add_argument("--season", type=int, default=None, help="Audite une seule saison (ex. 2024).")
    parser.add_argument("--from-season", type=int, default=None, help="Première saison à auditer, incluse (ex. 2026).")
    parser.add_argument("--to-season", type=int, default=None, help="Dernière saison à auditer, incluse (ex. 2022).")
    parser.add_argument("--output", type=Path, default=Path("reports/api_fixture_mapping_audit.json"))
    args = parser.parse_args()
    if (args.from_season is None) != (args.to_season is None):
        parser.error("--from-season et --to-season doivent être fournis ensemble.")
    if args.season is not None and args.from_season is not None:
        parser.error("--season ne peut pas être combiné avec --from-season/--to-season.")
    first, last = (args.season if args.season is not None else current_season(),) * 2 if args.from_season is None else (args.from_season, args.to_season)
    if first < last:
        parser.error("--from-season doit être supérieur ou égal à --to-season.")
    api_key = os.environ.get("API_FOOTBALL_KEY", "").strip()
    if not api_key:
        print("ERREUR : définis la variable d'environnement API_FOOTBALL_KEY.")
        return 2
    seasons = list(range(first, last - 1, -1))
    print("Saisons à auditer (récent vers ancien) : " + ", ".join(map(str, seasons)))
    print(f"Maximum théorique : {len(seasons) * len(LEAGUES)} appels API.")
    print("Les saisons refusées explicitement par le forfait seront ignorées.")
    all_exact, all_ambiguous, all_unmatched = [], [], []
    processed, unavailable = [], []
    total_local = total_api = 0
    for season in seasons:
        start_date, end_date = date(season, 7, 1), date(season + 1, 6, 30)
        print(f"\n--- Saison {season}-{str(season + 1)[-2:]} ---")
        try:
            fixtures = fetch_api_fixtures(api_key, season)
        except Exception as error:
            if is_season_access_error(error):
                print(f"Saison inaccessible avec ce forfait : {error}")
                unavailable.append({"season": season, "reason": str(error)})
                continue
            print(f"ARRÊT : erreur API pendant la saison {season} : {error}")
            print("Aucune saison plus ancienne ne sera appelée pour préserver le quota.")
            break
        local_rows = load_local_matches(start_date, end_date)
        exact, ambiguous, unmatched = match_fixtures(fixtures, local_rows)
        all_exact.extend(exact); all_ambiguous.extend(ambiguous); all_unmatched.extend(unmatched)
        total_api += len(fixtures); total_local += len(local_rows); processed.append(season)
        print(f"Fixtures API : {len(fixtures)} | locaux : {len(local_rows)} | exactes : {len(exact)} | ambiguës : {len(ambiguous)} | sans correspondance : {len(unmatched)}")
    report = {
        "season_range_descending": seasons, "seasons_processed": processed,
        "seasons_unavailable": unavailable, "api_fixtures": total_api,
        "local_matches": total_local, "exact_matches": all_exact,
        "ambiguous_matches": all_ambiguous, "unmatched_api_fixtures": all_unmatched,
        "business_data_modified": False,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print("\n=== BILAN GLOBAL ===")
    print(f"Saisons traitées : {processed}")
    print(f"Saisons refusées par le forfait : {[item['season'] for item in unavailable]}")
    print(f"Fixtures API-Football : {total_api}")
    print(f"Matchs locaux : {total_local}")
    print(f"Correspondances exactes : {len(all_exact)}")
    print(f"Correspondances ambiguës : {len(all_ambiguous)}")
    print(f"Sans correspondance exacte : {len(all_unmatched)}")
    print(f"Rapport : {args.output}")
    print("Appels API : au maximum 5 par saison effectivement tentée.")
    print("Aucune donnée métier PostgreSQL modifiée.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
