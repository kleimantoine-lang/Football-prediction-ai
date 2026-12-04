
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "database" / "football.db"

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
    ],
}

with sqlite3.connect(DB) as conn:
    conn.execute("PRAGMA foreign_keys = ON")
    cursor = conn.cursor()

    # Vérification préalable de toutes les équipes et rencontres.
    to_insert = []

    for competition, fixtures in MATCHES.items():
        for date, home, away, hg, ag in fixtures:
            home_row = cursor.execute(
                "SELECT id FROM teams WHERE name = ?", (home,)
            ).fetchone()
            away_row = cursor.execute(
                "SELECT id FROM teams WHERE name = ?", (away,)
            ).fetchone()

            if not home_row or not away_row:
                raise ValueError(f"Équipe introuvable : {home} / {away}")

            existing = cursor.execute("""
                SELECT home_goals, away_goals
                FROM matches
                WHERE competition = ?
                  AND match_date = ?
                  AND home_team_id = ?
                  AND away_team_id = ?
            """, (competition, date, home_row[0], away_row[0])).fetchone()

            if existing:
                raise ValueError(
                    f"Match déjà présent : {competition} {date} {home} - {away}"
                )

            to_insert.append((
                competition, date, home_row[0], away_row[0], hg, ag
            ))

    if len(to_insert) != 20:
        raise ValueError("Le nombre de matchs à importer n'est pas égal à 20.")

    print(f"\n{len(to_insert)} matchs prêts à être importés.")
    confirmation = input(
        "Tape AJOUTER LES 20 MATCHS pour confirmer : "
    )

    if confirmation != "AJOUTER LES 20 MATCHS":
        raise ValueError("Importation annulée.")

    cursor.executemany("""
        INSERT INTO matches (
            competition, match_date,
            home_team_id, away_team_id,
            home_goals, away_goals, status
        )
        VALUES (?, ?, ?, ?, ?, ?, 'finished')
    """, to_insert)

    errors = cursor.execute("PRAGMA foreign_key_check").fetchall()

    if errors:
        raise ValueError(f"Erreurs de clés étrangères : {errors}")

    conn.commit()

    print("\n===== IMPORTATION RÉUSSIE =====")
    print(f"Matchs ajoutés : {len(to_insert)}")
    print(
        "Total des matchs :",
        cursor.execute("SELECT COUNT(*) FROM matches").fetchone()[0]
    )
