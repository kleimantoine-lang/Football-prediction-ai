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


def normalize_name(value: str | None) -> str:
    value = unicodedata.normalize("NFKD", value or "")
    value = "".join(char for char in value if not unicodedata.combining(char))
    value = value.casefold()
    return re.sub(r"[^a-z0-9]+", "", value)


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
    for competition, league_id in LEAGUES.items():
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


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Compare les fixtures locales et API-Football sans modifier les données métier."
    )
    parser.add_argument("--season", type=int, default=current_season())
    parser.add_argument("--output", type=Path, default=Path("reports/api_fixture_mapping_audit.json"))
    args = parser.parse_args()

    api_key = os.environ.get("API_FOOTBALL_KEY", "").strip()
    if not api_key:
        print("ERREUR : définis la variable d'environnement API_FOOTBALL_KEY.")
        return 2

    start_date = date(args.season, 7, 1)
    end_date = date(args.season + 1, 6, 30)
    print(f"Saison auditée : {args.season}-{str(args.season + 1)[-2:]}")
    print("Appels API prévus : 5 (un par championnat).")
    local_rows = load_local_matches(start_date, end_date)
    fixtures = fetch_api_fixtures(api_key, args.season)

    local_by_day = defaultdict(list)
    for row in local_rows:
        match_id, competition, match_date, home, away, status, home_goals, away_goals = row
        local_by_day[(competition, match_date)].append({
            "match_id": match_id,
            "home": home,
            "away": away,
            "home_norm": normalize_name(home),
            "away_norm": normalize_name(away),
            "status": status,
            "home_goals": home_goals,
            "away_goals": away_goals,
        })

    exact, ambiguous, unmatched = [], [], []
    for fixture in fixtures:
        key = (fixture["competition"], fixture["match_date"])
        candidates = local_by_day.get(key, [])
        home_norm = normalize_name(fixture["home_name"])
        away_norm = normalize_name(fixture["away_name"])
        matches = [
            row for row in candidates
            if row["home_norm"] == home_norm and row["away_norm"] == away_norm
        ]
        if len(matches) == 1:
            exact.append({
                **fixture,
                "local_match_id": matches[0]["match_id"],
                "local_status": matches[0]["status"],
                "local_score": [matches[0]["home_goals"], matches[0]["away_goals"]],
            })
        elif len(matches) > 1:
            ambiguous.append({
                "fixture_id": fixture["fixture_id"],
                "competition": fixture["competition"],
                "match_date": fixture["match_date"].isoformat(),
                "home": fixture["home_name"],
                "away": fixture["away_name"],
                "home_api_id": fixture["home_api_id"],
                "away_api_id": fixture["away_api_id"],
                "local_match_ids": [row["match_id"] for row in matches],
            })
        else:
            suggestions = []
            for row in candidates:
                score = difflib.SequenceMatcher(
                    None,
                    home_norm + "|" + away_norm,
                    row["home_norm"] + "|" + row["away_norm"],
                ).ratio()
                suggestions.append({
                    "match_id": row["match_id"],
                    "home": row["home"],
                    "away": row["away"],
                    "similarity": round(score, 3),
                })
            suggestions.sort(key=lambda item: item["similarity"], reverse=True)
            unmatched.append({
                "fixture_id": fixture["fixture_id"],
                "competition": fixture["competition"],
                "match_date": fixture["match_date"].isoformat(),
                "home": fixture["home_name"],
                "away": fixture["away_name"],
                "home_api_id": fixture["home_api_id"],
                "away_api_id": fixture["away_api_id"],
                "same_day_local_candidates": suggestions[:3],
            })

    report = {
        "season": args.season,
        "api_fixtures": len(fixtures),
        "local_matches": len(local_rows),
        "exact_matches": exact,
        "ambiguous_matches": ambiguous,
        "unmatched_api_fixtures": unmatched,
        "business_data_modified": False,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")

    print("\n=== RÉSULTAT DU RAPPROCHEMENT ===")
    print(f"Fixtures API-Football : {len(fixtures)}")
    print(f"Matchs locaux sur la saison : {len(local_rows)}")
    print(f"Correspondances exactes et uniques : {len(exact)}")
    print(f"Correspondances ambiguës : {len(ambiguous)}")
    print(f"Fixtures sans correspondance exacte : {len(unmatched)}")
    print(f"Rapport : {args.output}")
    print("Aucune donnée métier PostgreSQL modifiée.")
    if ambiguous:
        print("\nATTENTION : correspondances ambiguës à examiner avant tout backfill.")
    if unmatched:
        print("\nExemples de fixtures sans correspondance exacte :")
        for item in unmatched[:15]:
            print(
                f"- {item['match_date']} | {item['competition']} | "
                f"{item['home']} - {item['away']}"
            )
            for suggestion in item["same_day_local_candidates"][:2]:
                print(
                    f"    candidat local #{suggestion['match_id']}: "
                    f"{suggestion['home']} - {suggestion['away']} "
                    f"(similarité {suggestion['similarity']})"
                )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
