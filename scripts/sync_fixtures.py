"""Synchronise upcoming fixtures and completed results from OpenFootball.

This free source provides match schedules and final scores. It does not provide
live events or detailed event statistics; team metrics are calculated locally
from the historical results already stored in SQLite.
"""
import json
import sqlite3
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path
import sys

ROOT_DIR = Path(__file__).resolve().parents[1]
DB_PATH = ROOT_DIR / "data" / "database" / "football.db"
sys.path.insert(0, str(ROOT_DIR))
from src.statistics.prediction_history import settle_finished_predictions
BASE_URL = "https://raw.githubusercontent.com/openfootball/football.json/master"

LEAGUES = {
    "Premier League": ("en.1.json", "Angleterre"),
    "Liga": ("es.1.json", "Espagne"),
    "Serie A": ("it.1.json", "Italie"),
    "Bundesliga": ("de.1.json", "Allemagne"),
    "Ligue 1": ("fr.1.json", "France"),
}


def season_labels(today=None):
    """Return current and previous season labels (July-June season)."""
    today = today or date.today()
    start_year = today.year if today.month >= 7 else today.year - 1
    current = f"{start_year}-{str(start_year + 1)[-2:]}"
    previous = f"{start_year - 1}-{str(start_year)[-2:]}"
    return [previous, current]


def extract_full_time_score(match):
    score = match.get("score")
    if isinstance(score, dict):
        score = score.get("ft")
    if isinstance(score, list) and len(score) >= 2:
        home, away = score[0], score[1]
        if isinstance(home, int) and isinstance(away, int):
            return home, away
    return None


def fetch_season(season, filename):
    url = f"{BASE_URL}/{season}/{filename}"
    request = urllib.request.Request(
        url, headers={"User-Agent": "FootballPredictionAI/1.0"}
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        payload = json.loads(response.read().decode("utf-8-sig"))
    return payload.get("matches", [])


def get_team_id(cursor, name, country):
    cursor.execute(
        "INSERT OR IGNORE INTO teams (name, country) VALUES (?, ?)",
        (name, country),
    )
    cursor.execute("SELECT id FROM teams WHERE name = ?", (name,))
    row = cursor.fetchone()
    if row is None:
        raise RuntimeError(f"Unable to create/find team: {name}")
    return row[0]


def upsert_match(cursor, competition, country, match):
    match_date = match.get("date")
    home_name = match.get("team1")
    away_name = match.get("team2")
    if not match_date or not home_name or not away_name:
        return "skipped"

    home_id = get_team_id(cursor, home_name, country)
    away_id = get_team_id(cursor, away_name, country)
    score = extract_full_time_score(match)

    cursor.execute(
        """SELECT id, home_goals, away_goals, status
           FROM matches
           WHERE competition = ? AND match_date = ?
             AND home_team_id = ? AND away_team_id = ?
           ORDER BY id DESC LIMIT 1""",
        (competition, match_date, home_id, away_id),
    )
    existing = cursor.fetchone()

    if existing:
        match_id, old_home, old_away, old_status = existing
        if score is not None:
            cursor.execute(
                """UPDATE matches
                   SET home_goals = ?, away_goals = ?, status = 'finished'
                   WHERE id = ?""",
                (score[0], score[1], match_id),
            )
            return "updated" if old_home != score[0] or old_away != score[1] or old_status != "finished" else "unchanged"
        # Never erase a previously imported final score if a provider temporarily
        # publishes a fixture without its score.
        if old_home is None or old_away is None:
            cursor.execute(
                "UPDATE matches SET status = 'scheduled' WHERE id = ?",
                (match_id,),
            )
        return "unchanged"

    goals = score if score is not None else (None, None)
    status = "finished" if score is not None else "scheduled"
    cursor.execute(
        """INSERT INTO matches
           (competition, match_date, home_team_id, away_team_id,
            home_goals, away_goals, status)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (competition, match_date, home_id, away_id, goals[0], goals[1], status),
    )
    return "inserted"


def main():
    if not DB_PATH.exists():
        raise FileNotFoundError(
            f"Database not found at {DB_PATH}. Run the historical import first."
        )

    totals = {"inserted": 0, "updated": 0, "unchanged": 0, "skipped": 0}
    successful_sources = 0
    seasons = season_labels()

    with sqlite3.connect(DB_PATH) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        cursor = connection.cursor()

        for competition, (filename, country) in LEAGUES.items():
            for season in seasons:
                try:
                    matches = fetch_season(season, filename)
                except urllib.error.HTTPError as error:
                    if error.code == 404:
                        print(f"[INFO] Source not published: {competition} {season}")
                        continue
                    raise
                except (urllib.error.URLError, TimeoutError) as error:
                    print(f"[WARN] Download failed for {competition} {season}: {error}")
                    continue

                successful_sources += 1
                season_counts = {key: 0 for key in totals}
                for match in matches:
                    outcome = upsert_match(cursor, competition, country, match)
                    season_counts[outcome] += 1
                    totals[outcome] += 1
                connection.commit()
                print(f"{competition} {season}: {season_counts}")

        settled_predictions = settle_finished_predictions(connection)
        print(f"Predictions automatically settled: {settled_predictions}")

    if successful_sources == 0:
        raise RuntimeError("No OpenFootball season file could be downloaded.")

    print(f"Sync completed. Summary: {totals}")


if __name__ == "__main__":
    main()
