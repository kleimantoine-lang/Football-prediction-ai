
import json
import sqlite3
import urllib.request
import urllib.error
from pathlib import Path

# Chemin de notre projet et de la base de données
ROOT_DIR = Path(__file__).resolve().parents[1]
DB_PATH = ROOT_DIR / "data" / "database" / "football.db"

# Championnats et codes utilisés par OpenFootball
LEAGUES = {
    "Premier League": ("en.1.json", "Angleterre"),
    "Liga": ("es.1.json", "Espagne"),
    "Serie A": ("it.1.json", "Italie"),
    "Bundesliga": ("de.1.json", "Allemagne"),
}

BASE_URL = (
    "https://raw.githubusercontent.com/"
    "openfootball/football.json/master"
)


def get_team_id(cursor, team_name, country):
    cursor.execute(
        "INSERT OR IGNORE INTO teams (name, country) VALUES (?, ?)",
        (team_name, country)
    )

    cursor.execute(
        "SELECT id FROM teams WHERE name = ?",
        (team_name,)
    )

    return cursor.fetchone()[0]


def import_season(cursor, season, league, filename, country):
    url = f"{BASE_URL}/{season}/{filename}"

    try:
        request = urllib.request.Request(
            url,
            headers={"User-Agent": "FootballPredictionAI/1.0"}
        )

        with urllib.request.urlopen(request, timeout=30) as response:
            data = json.loads(response.read().decode("utf-8-sig"))

    except urllib.error.HTTPError as error:
        print(f"Fichier indisponible : {league} {season} ({error.code})")
        return 0

    except Exception as error:
        print(f"Erreur de téléchargement : {league} {season} : {error}")
        return 0

    imported = 0

    for match in data.get("matches", []):
        date = match.get("date")
        home = match.get("team1")
        away = match.get("team2")

        score = match.get("score")

        if isinstance(score, dict):
            full_time = score.get("ft")
        elif isinstance(score, list):
            full_time = score
        else:
            full_time = None

        # On ignore les matchs sans score final
        if (
            not date
            or not home
            or not away
            or not isinstance(full_time, list)
            or len(full_time) != 2
            or full_time[0] is None
            or full_time[1] is None
        ):
            continue

        home_goals, away_goals = full_time

        home_id = get_team_id(cursor, home, country)
        away_id = get_team_id(cursor, away, country)

        # Évite les doublons si on relance le programme
        cursor.execute("""
            SELECT id FROM matches
            WHERE competition = ?
            AND match_date = ?
            AND home_team_id = ?
            AND away_team_id = ?
        """, (league, date, home_id, away_id))

        if cursor.fetchone():
            continue

        cursor.execute("""
            INSERT INTO matches (
                competition,
                match_date,
                home_team_id,
                away_team_id,
                home_goals,
                away_goals,
                status
            )
            VALUES (?, ?, ?, ?, ?, ?, 'finished')
        """, (
            league,
            date,
            home_id,
            away_id,
            home_goals,
            away_goals
        ))

        imported += 1

    return imported


def main():
    if not DB_PATH.exists():
        print("Base de données introuvable.")
        return

    total = 0

    with sqlite3.connect(DB_PATH) as conn:
        cursor = conn.cursor()
        cursor.execute("PRAGMA foreign_keys = ON")

        for year in range(2015, 2026):
            season = f"{year}-{str(year + 1)[-2:]}"

            for league, (filename, country) in LEAGUES.items():
                count = import_season(
                    cursor,
                    season,
                    league,
                    filename,
                    country
                )

                conn.commit()
                total += count

                print(f"{league} {season} : {count} matchs importés")

    print("--------------------------------")
    print(f"TOTAL : {total} nouveaux matchs importés")
    print("Importation terminée.")


if __name__ == "__main__":
    main()
