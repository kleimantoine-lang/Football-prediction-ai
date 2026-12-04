
import sqlite3
from pathlib import Path
from collections import Counter

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "database" / "football.db"

PAIRS = [
    ("Juventus", "Juventus FC"),
    ("Hellas Verona", "Hellas Verona FC"),
    ("Real Madrid", "Real Madrid CF"),
    ("Real Valladolid", "Real Valladolid CF"),
]

with sqlite3.connect(DB) as conn:
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("BEGIN IMMEDIATE")

    try:
        id_mapping = {}

        print("\n===== VÉRIFICATION DES 4 CLUBS =====")

        for old_name, new_name in PAIRS:
            old = conn.execute(
                "SELECT id FROM teams WHERE name = ?",
                (old_name,)
            ).fetchone()

            new = conn.execute(
                "SELECT id FROM teams WHERE name = ?",
                (new_name,)
            ).fetchone()

            if not old or not new:
                raise ValueError(
                    f"Équipe manquante : {old_name} / {new_name}"
                )

            id_mapping[old[0]] = new[0]
            print(f"OK : {old_name} ({old[0]}) -> {new_name} ({new[0]})")

        # Vérifier les autres tables qui référencent teams.
        tables = conn.execute("""
            SELECT name FROM sqlite_master
            WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
        """).fetchall()

        for (table,) in tables:
            foreign_keys = conn.execute(
                f'PRAGMA foreign_key_list("{table}")'
            ).fetchall()

            for fk in foreign_keys:
                if fk[2] == "teams" and table != "matches":
                    raise ValueError(
                        f"Référence supplémentaire détectée dans {table}."
                    )

        # Rechercher les doublons potentiels après fusion.
        placeholders = ",".join("?" for _ in id_mapping)

        affected = conn.execute(f"""
            SELECT id, competition, match_date,
                   home_team_id, away_team_id,
                   home_goals, away_goals
            FROM matches
            WHERE home_team_id IN ({placeholders})
               OR away_team_id IN ({placeholders})
        """, tuple(id_mapping) + tuple(id_mapping)).fetchall()

        keys = Counter()

        for row in affected:
            match_id, competition, date, home, away, hg, ag = row
            home = id_mapping.get(home, home)
            away = id_mapping.get(away, away)
            keys[(competition, date, home, away, hg, ag)] += 1

        duplicates = [
            (key, count)
            for key, count in keys.items()
            if count > 1
        ]

        if duplicates:
            for duplicate in duplicates:
                print("Doublon potentiel :", duplicate)
            raise ValueError("Fusion annulée : doublons détectés.")

        total_before = conn.execute(
            "SELECT COUNT(*) FROM matches"
        ).fetchone()[0]

        print("\n===== CONTRÔLE TERMINÉ =====")
        print(f"Paires vérifiées : {len(PAIRS)}")
        print(f"Matchs concernés : {len(affected)}")
        print(f"Matchs dans la base : {total_before}")
        print("Doublons potentiels : 0")

        confirmation = input(
            "\nTape FUSIONNER LES 4 CLUBS pour confirmer : "
        )

        if confirmation != "FUSIONNER LES 4 CLUBS":
            raise ValueError("Fusion annulée par l'utilisateur.")

        for old_id, new_id in id_mapping.items():
            conn.execute(
                "UPDATE matches SET home_team_id = ? WHERE home_team_id = ?",
                (new_id, old_id)
            )
            conn.execute(
                "UPDATE matches SET away_team_id = ? WHERE away_team_id = ?",
                (new_id, old_id)
            )

        errors = conn.execute(
            "PRAGMA foreign_key_check"
        ).fetchall()

        if errors:
            raise ValueError(f"Erreurs de clés étrangères : {errors}")

        conn.executemany(
            "DELETE FROM teams WHERE id = ?",
            [(team_id,) for team_id in id_mapping]
        )

        conn.commit()

        total_after = conn.execute(
            "SELECT COUNT(*) FROM matches"
        ).fetchone()[0]

        remaining = conn.execute(
            "SELECT COUNT(*) FROM teams"
        ).fetchone()[0]

        print("\n===== FUSION RÉUSSIE =====")
        print(f"Clubs fusionnés : {len(PAIRS)}")
        print(f"Matchs avant : {total_before}")
        print(f"Matchs après : {total_after}")
        print(f"Équipes restantes : {remaining}")

    except Exception as error:
        conn.rollback()
        print(f"\nFUSION ANNULÉE : {error}")
