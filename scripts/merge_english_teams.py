
import sqlite3
from pathlib import Path
from collections import Counter

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "database" / "football.db"

# Ancien nom -> nom à conserver
PAIRS = [
    ("Aston Villa", "Aston Villa FC"),
    ("Brighton & Hove Albion", "Brighton & Hove Albion FC"),
    ("Crystal Palace", "Crystal Palace FC"),
    ("Leicester City", "Leicester City FC"),
    ("Manchester United", "Manchester United FC"),
    ("Newcastle United", "Newcastle United FC"),
    ("Norwich City", "Norwich City FC"),
    ("Sheffield United", "Sheffield United FC"),
    ("Tottenham Hotspur", "Tottenham Hotspur FC"),
    ("West Bromwich Albion", "West Bromwich Albion FC"),
    ("West Ham United", "West Ham United FC"),
    ("Wolverhampton Wanderers", "Wolverhampton Wanderers FC"),
]

with sqlite3.connect(DB) as conn:
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("BEGIN IMMEDIATE")

    try:
        # 1. Vérifier les équipes et construire les correspondances.
        id_mapping = {}
        old_ids = []
        new_ids = []

        print("\n===== VÉRIFICATION DES 12 CLUBS =====")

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

            old_id = old[0]
            new_id = new[0]

            if old_id == new_id:
                raise ValueError("Deux équipes ont le même identifiant.")

            id_mapping[old_id] = new_id
            old_ids.append(old_id)
            new_ids.append(new_id)

            print(
                f"OK : {old_name} ({old_id}) "
                f"-> {new_name} ({new_id})"
            )

        # 2. Vérifier les références vers la table teams.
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
                        f"Référence à teams dans {table}. "
                        "Vérification manuelle nécessaire."
                    )

        # 3. Repérer les doublons potentiels après fusion.
        placeholders = ",".join("?" for _ in id_mapping)

        affected_matches = conn.execute(f"""
            SELECT
                id, competition, match_date,
                home_team_id, away_team_id,
                home_goals, away_goals
            FROM matches
            WHERE home_team_id IN ({placeholders})
               OR away_team_id IN ({placeholders})
        """, tuple(id_mapping) + tuple(id_mapping)).fetchall()

        keys = Counter()

        for row in affected_matches:
            match_id, competition, date, home, away, hg, ag = row

            home = id_mapping.get(home, home)
            away = id_mapping.get(away, away)

            key = (competition, date, home, away, hg, ag)
            keys[key] += 1

        duplicates = [
            (key, count)
            for key, count in keys.items()
            if count > 1
        ]

        if duplicates:
            print("\nDoublons potentiels détectés :")
            for key, count in duplicates:
                print(count, key)

            raise ValueError(
                "Fusion annulée : doublons à examiner."
            )

        # 4. Compter les matchs concernés.
        total_before = conn.execute(
            "SELECT COUNT(*) FROM matches"
        ).fetchone()[0]

        print("\n===== CONTRÔLE TERMINÉ =====")
        print(f"Paires vérifiées : {len(PAIRS)}")
        print(f"Matchs concernés : {len(affected_matches)}")
        print(f"Matchs dans la base : {total_before}")
        print("Doublons potentiels : 0")

        confirmation = input(
            "\nTape FUSIONNER LES 12 CLUBS pour confirmer : "
        )

        if confirmation != "FUSIONNER LES 12 CLUBS":
            raise ValueError("Fusion annulée par l'utilisateur.")

        # 5. Rattacher les matchs aux équipes conservées.
        for old_id, new_id in id_mapping.items():
            conn.execute(
                "UPDATE matches SET home_team_id = ? "
                "WHERE home_team_id = ?",
                (new_id, old_id)
            )

            conn.execute(
                "UPDATE matches SET away_team_id = ? "
                "WHERE away_team_id = ?",
                (new_id, old_id)
            )

        # 6. Vérifier les clés étrangères avant suppression.
        errors = conn.execute(
            "PRAGMA foreign_key_check"
        ).fetchall()

        if errors:
            raise ValueError(
                f"Erreurs de clés étrangères : {errors}"
            )

        # 7. Supprimer les anciennes entrées.
        conn.executemany(
            "DELETE FROM teams WHERE id = ?",
            [(team_id,) for team_id in old_ids]
        )

        conn.commit()

        total_after = conn.execute(
            "SELECT COUNT(*) FROM matches"
        ).fetchone()[0]

        remaining = conn.execute(
            "SELECT COUNT(*) FROM teams"
        ).fetchone()[0]

        print("\n===== FUSION RÉUSSIE =====")
        print(f"Équipes fusionnées : {len(PAIRS)}")
        print(f"Nombre de matchs avant : {total_before}")
        print(f"Nombre de matchs après : {total_after}")
        print(f"Équipes restantes : {remaining}")

    except Exception as error:
        conn.rollback()
        print(f"\nFUSION ANNULÉE : {error}")
