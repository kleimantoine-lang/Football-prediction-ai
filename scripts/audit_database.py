
import sqlite3
from pathlib import Path
from collections import defaultdict

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "database" / "football.db"

with sqlite3.connect(DB) as conn:
    cursor = conn.cursor()

    print("\n========== AUDIT DE LA BASE FOOTBALL AI ==========")

    # 1. Statistiques générales
    total_teams = cursor.execute(
        "SELECT COUNT(*) FROM teams"
    ).fetchone()[0]

    total_matches = cursor.execute(
        "SELECT COUNT(*) FROM matches"
    ).fetchone()[0]

    print(f"\nNombre d'équipes : {total_teams}")
    print(f"Nombre de matchs : {total_matches}")

    # 2. Équipes sans aucun match
    unused_teams = cursor.execute("""
        SELECT t.id, t.name
        FROM teams t
        LEFT JOIN matches m
          ON t.id = m.home_team_id OR t.id = m.away_team_id
        WHERE m.id IS NULL
        ORDER BY t.name
    """).fetchall()

    print(f"\n--- ÉQUIPES SANS MATCH : {len(unused_teams)} ---")
    for team in unused_teams:
        print(team)

    # 3. Équipes avec leurs volumes et dates
    team_data = cursor.execute("""
        SELECT
            t.id,
            t.name,
            COUNT(m.id),
            MIN(m.match_date),
            MAX(m.match_date)
        FROM teams t
        LEFT JOIN matches m
          ON (t.id = m.home_team_id OR t.id = m.away_team_id)
          AND m.home_goals IS NOT NULL
          AND m.away_goals IS NOT NULL
        GROUP BY t.id, t.name
        ORDER BY t.name
    """).fetchall()

    print("\n--- ÉQUIPES AVEC MOINS DE 10 MATCHS ---")
    for team_id, name, count, first, last in team_data:
        if count < 10:
            print(
                f"ID {team_id} | {name} | "
                f"{count} matchs | {first} -> {last}"
            )

    # 4. Recherche de noms très similaires
    print("\n--- NOMS POTENTIELLEMENT SIMILAIRES ---")

    by_normalized_name = defaultdict(list)

    for team_id, name, count, first, last in team_data:
        normalized = name.lower()
        for suffix in (" fc", " cf", " afc", " sc"):
            if normalized.endswith(suffix):
                normalized = normalized[:-len(suffix)]
                break
        by_normalized_name[normalized].append(
            (team_id, name, count, last)
        )

    found = False

    for normalized, teams in by_normalized_name.items():
        if len(teams) > 1:
            found = True
            print(f"\nGroupe : {normalized}")
            for team in teams:
                print(team)

    if not found:
        print("Aucun groupe détecté par cette méthode.")

    # 5. Vérification des matchs sans score
    missing_scores = cursor.execute("""
        SELECT COUNT(*)
        FROM matches
        WHERE home_goals IS NULL OR away_goals IS NULL
    """).fetchone()[0]

    print(f"\nMatchs sans score : {missing_scores}")

    # 6. Vérification des clés étrangères
    foreign_key_errors = cursor.execute(
        "PRAGMA foreign_key_check"
    ).fetchall()

    print(
        "\nErreurs de clés étrangères : "
        f"{len(foreign_key_errors)}"
    )

    for error in foreign_key_errors:
        print(error)

    print("\n========== FIN DE L'AUDIT ==========")
