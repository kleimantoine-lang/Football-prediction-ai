"""Synchronise fixtures and final scores from API-Football into local PostgreSQL.

Only API-mapped teams are imported. Existing final scores are never erased by
an incomplete or non-final provider response. OpenFootball is no longer used.
"""
from __future__ import annotations

import os
import sys
import time
from datetime import date, timedelta
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR))

from src.api.football import api_get
from src.database.postgres import postgres_connection
from src.statistics.prediction_history import settle_finished_predictions
from scripts.generate_daily_predictions import generate_missing_predictions

LEAGUES = {
    "Premier League": 39,
    "Liga": 140,
    "Serie A": 135,
    "Bundesliga": 78,
    "Ligue 1": 61,
}
FINAL_STATUSES = {"FT", "AET", "PEN"}
LIVE_STATUSES = {"1H", "HT", "2H", "ET", "BT", "P", "LIVE", "INT"}
POSTPONED_STATUSES = {"PST", "POSTP"}
CANCELLED_STATUSES = {"CANC", "ABD", "AWD", "WO"}
DAILY_REQUEST_SPACING_SECONDS = 8.6


def season_labels(today: date | None = None) -> list[int]:
    """Current and previous season start years, newest first."""
    today = today or date.today()
    current = today.year if today.month >= 7 else today.year - 1
    return [current, current - 1]


def is_season_access_error(error: Exception) -> bool:
    message = str(error).casefold()
    return (
        ("free plans" in message and "season" in message)
        or ("try from 2022 to 2024" in message)
        or ("plan" in message and "season" in message and "access" in message)
    )


def map_provider_status(status: str | None) -> str | None:
    code = (status or "").upper()
    if code in FINAL_STATUSES:
        return "finished"
    if code in LIVE_STATUSES:
        return "live"
    if code in POSTPONED_STATUSES:
        return "postponed"
    if code in CANCELLED_STATUSES:
        return "cancelled"
    if code in {"NS", "TBD"}:
        return "scheduled"
    return None


def extract_final_score(fixture: dict) -> tuple[int, int] | None:
    status = ((fixture.get("fixture") or {}).get("status") or {}).get("short")
    if str(status or "").upper() not in FINAL_STATUSES:
        return None
    goals = fixture.get("goals") or {}
    home, away = goals.get("home"), goals.get("away")
    if isinstance(home, int) and not isinstance(home, bool) and isinstance(away, int) and not isinstance(away, bool) and home >= 0 and away >= 0:
        return home, away
    return None


def fetch_season(api_key: str, season: int) -> list[dict]:
    fixtures: list[dict] = []
    for index, (competition, league_id) in enumerate(LEAGUES.items()):
        if index:
            time.sleep(DAILY_REQUEST_SPACING_SECONDS)
        payload = api_get("fixtures", {"league": league_id, "season": season}, api_key)
        response = payload.get("response")
        if not isinstance(response, list):
            raise RuntimeError(f"Réponse fixtures invalide pour {competition}, saison {season}.")
        for item in response:
            fixture = item.get("fixture") or {}
            teams = item.get("teams") or {}
            home, away = teams.get("home") or {}, teams.get("away") or {}
            fixture_date = fixture.get("date")
            if not fixture.get("id") or not fixture_date or not home.get("id") or not away.get("id"):
                continue
            fixtures.append({
                "fixture_id": int(fixture["id"]),
                "competition": competition,
                "match_date": date.fromisoformat(str(fixture_date)[:10]),
                "home_api_id": int(home["id"]),
                "away_api_id": int(away["id"]),
                "status_code": (fixture.get("status") or {}).get("short"),
                "score": extract_final_score(item),
            })
    return fixtures


def load_team_mapping(cursor) -> dict[int, int]:
    cursor.execute(
        "SELECT api_team_id, id FROM public.teams WHERE api_team_id IS NOT NULL"
    )
    return {int(api_id): int(team_id) for api_id, team_id in cursor.fetchall()}


def sync_fixture(cursor, fixture: dict, team_mapping: dict[int, int]) -> str:
    """Upsert one fixture by provider ID, then conservative team/date fallback."""
    home_id = team_mapping.get(fixture["home_api_id"])
    away_id = team_mapping.get(fixture["away_api_id"])
    if home_id is None or away_id is None:
        return "unmapped"

    fixture_id = fixture["fixture_id"]
    cursor.execute(
        """
        SELECT id, home_goals, away_goals, status
        FROM public.matches
        WHERE api_fixture_id = %s
        """,
        (fixture_id,),
    )
    existing = cursor.fetchone()

    if existing is None:
        match_date = fixture["match_date"]
        cursor.execute(
            """
            SELECT id, home_goals, away_goals, status
            FROM public.matches
            WHERE competition = %s
              AND home_team_id = %s AND away_team_id = %s
              AND match_date BETWEEN %s AND %s
            ORDER BY match_date, id
            """,
            (
                fixture["competition"], home_id, away_id,
                match_date - timedelta(days=1), match_date + timedelta(days=1),
            ),
        )
        candidates = cursor.fetchall()
        if len(candidates) > 1:
            return "ambiguous"
        existing = candidates[0] if candidates else None

    score = fixture.get("score")
    mapped_status = map_provider_status(fixture.get("status_code"))
    if mapped_status == "finished" and score is None:
        return "unchanged" if existing is not None else "skipped"

    if existing is None:
        if mapped_status is None:
            return "skipped"
        goals = score if score is not None else (None, None)
        cursor.execute(
            """
            INSERT INTO public.matches
                (api_fixture_id, competition, match_date, home_team_id,
                 away_team_id, home_goals, away_goals, status)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                fixture_id, fixture["competition"], fixture["match_date"],
                home_id, away_id, goals[0], goals[1],
                "finished" if score is not None else mapped_status,
            ),
        )
        return "inserted"

    match_id, old_home, old_away, old_status = existing
    if score is not None:
        cursor.execute(
            """
            UPDATE public.matches
            SET api_fixture_id = COALESCE(api_fixture_id, %s),
                home_goals = %s, away_goals = %s, status = 'finished'
            WHERE id = %s
            """,
            (fixture_id, score[0], score[1], match_id),
        )
        return "updated" if (old_home, old_away, old_status) != (score[0], score[1], "finished") else "unchanged"

    # Never downgrade a finished match or erase its final score.
    if old_home is not None and old_away is not None:
        if old_status == "finished":
            if fixture_id:
                cursor.execute(
                    "UPDATE public.matches SET api_fixture_id = COALESCE(api_fixture_id, %s) WHERE id = %s",
                    (fixture_id, match_id),
                )
            return "unchanged"

    if mapped_status is not None:
        cursor.execute(
            """
            UPDATE public.matches
            SET api_fixture_id = COALESCE(api_fixture_id, %s), status = %s
            WHERE id = %s
            """,
            (fixture_id, mapped_status, match_id),
        )
        return "updated" if old_status != mapped_status else "unchanged"

    return "unchanged"


def main() -> int:
    api_key = os.environ.get("API_FOOTBALL_KEY", "").strip()
    if not api_key:
        print("ERREUR : variable API_FOOTBALL_KEY absente.")
        return 2

    totals = {
        "inserted": 0, "updated": 0, "unchanged": 0,
        "unmapped": 0, "ambiguous": 0, "skipped": 0,
    }
    accessible_seasons = 0

    with postgres_connection() as connection:
        with connection.cursor() as cursor:
            team_mapping = load_team_mapping(cursor)
            if not team_mapping:
                raise RuntimeError("Aucune équipe ne possède d'api_team_id. Mapping préalable requis.")

            for season in season_labels():
                print(f"Synchronisation saison {season}-{str(season + 1)[-2:]}...")
                try:
                    fixtures = fetch_season(api_key, season)
                except Exception as error:
                    if is_season_access_error(error):
                        print(f"Saison {season} inaccessible avec le forfait API actuel : {error}")
                        continue
                    raise

                accessible_seasons += 1
                season_counts = {key: 0 for key in totals}
                for fixture in fixtures:
                    result = sync_fixture(cursor, fixture, team_mapping)
                    season_counts[result] += 1
                    totals[result] += 1
                connection.commit()
                print(f"Saison {season} : {season_counts}")

            if accessible_seasons == 0:
                raise RuntimeError(
                    "Aucune saison récente accessible avec la clé API actuelle. "
                    "Aucune donnée métier n'a été modifiée. Vérifie le forfait API-Football."
                )

        generated = generate_missing_predictions(connection)
        print(f"Prédictions automatiques : {generated}")

        settled = settle_finished_predictions(connection)
        print(f"Pronostics automatiquement réglés : {settled}")

    print(f"Synchronisation API-Football terminée : {totals}")
    print(f"Équipes API mappées disponibles : {len(team_mapping)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
