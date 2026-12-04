
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "database" / "football.db"

# Résultats vérifiés de la 38e journée 2024-2025
MATCHES = {
    "Liga": [
        ("2025-05-23", "Real Betis Balompié", "Valencia CF", 1, 1),
        ("2025-05-24", "Real Madrid CF", "Real Sociedad de Fútbol", 2, 0),
        ("2025-05-24", "CD Leganés", "Real Valladolid CF", 3, 0),
        ("2025-05-24", "RCD Espanyol de Barcelona", "UD Las Palmas", 2, 0),
        ("2025-05-24", "Deportivo Alavés", "CA Osasuna", 1, 1),
        ("2025-05-24", "Getafe CF", "RC Celta de Vigo", 1, 2),
        ("2025-05-24", "Rayo Vallecano de Madrid", "RCD Mallorca", 0, 0),
        ("2025-05-25", "Girona FC", "Club Atlético de Madrid", 0, 4),
        ("2025-05-25", "Villarreal CF", "Sevilla FC", 4, 2),
        ("2025-05-25", "Athletic Club", "FC Barcelona", 0, 3),
    ],
    "Serie A": [
        ("2025-05-23", "Como 1907", "FC Internazionale Milano", 0, 2),
        ("2025-05-23", "SSC Napoli", "Cagliari Calcio", 2, 0),
        ("2025-05-24", "Bologna FC 1909", "Genoa CFC", 1, 3),
        ("2025-05-24", "AC Milan", "AC Monza", 2, 0),
        ("2025-05-25", "Atalanta BC", "Parma Calcio 1913", 2, 3),
        ("2025-05-25", "Empoli FC", "Hellas Verona FC", 1, 2),
        ("2025-05-25", "SS Lazio", "US Lecce", 0, 1),
        ("2025-05-25", "Torino FC", "AS Roma", 0, 2),
        ("2025-05-25", "Udinese Calcio", "ACF Fiorentina", 2, 3),
        ("2025-05-25", "Venezia FC", "Juventus FC", 2, 3),
    ]
}

conn = sqlite3.connect(DB)
cursor = conn.cursor()

missing = []
already_present = []
team_errors = []

print("\n========== VÉRIFICATION DES 20 MATCHS ==========")

for competition, fixtures in MATCHES.items():
    print(f"\n--- {competition} ---")

    for date, home, away, hg, ag in fixtures:
        home_row = cursor.execute(
            "SELECT id FROM teams WHERE name = ?",
            (home,)
        ).fetchone()

        away_row = cursor.execute(
            "SELECT id FROM teams WHERE name = ?",
            (away,)
        ).fetchone()

        if not home_row or not away_row:
            print(f"ÉQUIPE INTROUVABLE : {home} / {away}")
            team_errors.append((competition, home, away))
            continue

        existing = cursor.execute("""
            SELECT home_goals, away_goals
            FROM matches
            WHERE competition = ?
              AND match_date = ?
              AND home_team_id = ?
              AND away_team_id = ?
        """, (competition, date, home_row[0], away_row[0])).fetchone()

        if existing:
            if existing == (hg, ag):
                print(f"DÉJÀ PRÉSENT : {date} | {home} {hg}-{ag} {away}")
                already_present.append((competition, date))
            else:
                print(
                    f"SCORE DIFFÉRENT : {date} | {home} "
                    f"base={existing}, attendu={(hg, ag)}"
                )
                team_errors.append((competition, date, "score différent"))
        else:
            print(f"MANQUANT : {date} | {home} {hg}-{ag} {away}")
            missing.append((competition, date, home, away, hg, ag))

print("\n========== BILAN ==========")
print(f"Matchs vérifiés : 20")
print(f"Matchs manquants : {len(missing)}")
print(f"Déjà présents correctement : {len(already_present)}")
print(f"Anomalies : {len(team_errors)}")

conn.close()
