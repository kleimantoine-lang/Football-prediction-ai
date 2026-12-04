
import sys
import sqlite3
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from src.statistics import prediction_engine as engine
from src.statistics.calibrated_prediction import (
    predict_calibrated_match,
    display_calibrated_prediction
)

DB_PATH = ROOT_DIR / "data" / "database" / "football.db"

# Paramètres identiques à ceux utilisés pour entraîner les calibrateurs.
engine.RECENT_MATCHES = 20
engine.VENUE_WEIGHT = 0.60
engine.GENERAL_WEIGHT = 0.40


def find_team(cursor, search):
    cursor.execute(
        "SELECT id, name FROM teams WHERE name LIKE ?",
        (f"%{search}%",)
    )

    teams = cursor.fetchall()

    if len(teams) != 1:
        print(f"\nRecherche de l'équipe : {search}")
        for team_id, name in teams:
            print(f"- {team_id} : {name}")

        raise ValueError(
            f"Recherche ambiguë ou équipe introuvable : {search}"
        )

    return teams[0]


def main():

    print("=" * 55)
    print("TEST D'UNE PRÉDICTION CALIBRÉE")
    print("=" * 55)

    connection = sqlite3.connect(DB_PATH)

    try:
        cursor = connection.cursor()

        home_id, home_name = find_team(cursor, "Arsenal")
        away_id, away_name = find_team(cursor, "Manchester City")

        print(f"\nMatch : {home_name} - {away_name}")
        print("Compétition : Premier League")
        print("Date de référence : 2026-05-01")

        result = predict_calibrated_match(
            cursor=cursor,
            home_team_id=home_id,
            away_team_id=away_id,
            competition="Premier League",
            as_of_date="2026-05-01"
        )

        display_calibrated_prediction(result)

    finally:
        connection.close()


if __name__ == "__main__":
    main()
