
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "database" / "football.db"

OLD_ID = 20
NEW_ID = 14496

with sqlite3.connect(DB) as conn:
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("BEGIN IMMEDIATE")

    try:
        # Vérifier que les deux équipes existent.
        teams = conn.execute(
            "SELECT id, name FROM teams WHERE id IN (?, ?)",
            (OLD_ID, NEW_ID)
        ).fetchall()

        if len(teams) != 2:
            raise ValueError("Les deux équipes n'ont pas été trouvées.")

        print("Équipes détectées :")
        for team in teams:
            print(team)

        # Vérifier les références vers la table teams.
        tables = conn.execute("""
            SELECT name
            FROM sqlite_master
            WHERE type = 'table'
              AND name NOT LIKE 'sqlite_%'
        """).fetchall()

        for (table,) in tables:
            foreign_keys = conn.execute(
                f'PRAGMA foreign_key_list("{table}")'
            ).fetchall()

            for fk in foreign_keys:
                if fk[2] == "teams" and table != "matches":
                    raise ValueError(
                        f"Référence supplémentaire détectée dans {table}. "
                        "Fusion interrompue."
                    )

        # Vérifier les doublons après remplacement de OLD_ID par NEW_ID.
        duplicates = conn.execute("""
            SELECT
                competition,
                match_date,
                CASE WHEN home_team_id = ? THEN ?
                     ELSE home_team_id END AS home_id,
                CASE WHEN away_team_id = ? THEN ?
                     ELSE away_team_id END AS away_id,
                home_goals,
                away_goals,
                COUNT(*) AS total
            FROM matches
            WHERE home_team_id IN (?, ?)
               OR away_team_id IN (?, ?)
            GROUP BY
                competition, match_date, home_id, away_id,
                home_goals, away_goals
            HAVING COUNT(*) > 1
        """, (
            OLD_ID, NEW_ID,
            OLD_ID, NEW_ID,
            OLD_ID, NEW_ID,
            OLD_ID, NEW_ID
        )).fetchall()

        if duplicates:
            print("\nDoublons détectés :")
            for duplicate in duplicates:
                print(duplicate)
            raise ValueError(
                "Fusion annulée : des doublons doivent être examinés."
            )

        # Compter les matchs concernés.
        old_matches = conn.execute("""
            SELECT COUNT(*)
            FROM matches
            WHERE home_team_id = ? OR away_team_id = ?
        """, (OLD_ID, OLD_ID)).fetchone()[0]

        print(f"\nMatchs à rattacher : {old_matches}")

        confirmation = input(
            "\nPour confirmer la fusion, tape FUSIONNER : "
        )

        if confirmation != "FUSIONNER":
            raise ValueError("Fusion annulée par l'utilisateur.")

        # Rattacher les anciens matchs à l'équipe principale.
        conn.execute("""
            UPDATE matches
            SET home_team_id = ?
            WHERE home_team_id = ?
        """, (NEW_ID, OLD_ID))

        conn.execute("""
            UPDATE matches
            SET away_team_id = ?
            WHERE away_team_id = ?
        """, (NEW_ID, OLD_ID))

        # Vérifier l'intégrité des clés étrangères.
        errors = conn.execute(
            "PRAGMA foreign_key_check"
        ).fetchall()

        if errors:
            raise ValueError(
                f"Problème de clés étrangères : {errors}"
            )

        # Supprimer l'ancienne entrée devenue inutile.
        conn.execute(
            "DELETE FROM teams WHERE id = ?",
            (OLD_ID,)
        )

        conn.commit()

        total = conn.execute("""
            SELECT COUNT(*)
            FROM matches
            WHERE home_team_id = ? OR away_team_id = ?
        """, (NEW_ID, NEW_ID)).fetchone()[0]

        print("\n===== FUSION RÉUSSIE =====")
        print(f"Équipe conservée : Manchester City FC")
        print(f"Matchs associés : {total}")

    except Exception as error:
        conn.rollback()
        print(f"\nFUSION ANNULÉE : {error}")
