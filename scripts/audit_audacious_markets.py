"""Read-only audit of local data needed by Paris Audacieux markets.

This script never changes the database and never calls an external API.
Run it locally with: python scripts/audit_audacious_markets.py
"""
from src.database.postgres import postgres_connection


def _columns(cursor, table_name):
    cursor.execute(
        """
        SELECT column_name
        FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = %s
        ORDER BY ordinal_position
        """,
        (table_name,),
    )
    return {row[0] for row in cursor.fetchall()}


def audit():
    with postgres_connection() as connection:
        with connection.cursor() as cursor:
            match_columns = _columns(cursor, "matches")
            player_columns = _columns(cursor, "player_match_stats")

            card_terms = ("card", "yellow", "red", "booking")
            shot_terms = ("shot", "shots")

            match_card_fields = sorted(
                name for name in match_columns
                if any(term in name.lower() for term in card_terms)
            )
            match_shot_fields = sorted(
                name for name in match_columns
                if any(term in name.lower() for term in shot_terms)
            )
            player_card_fields = sorted(
                name for name in player_columns
                if any(term in name.lower() for term in card_terms)
            )
            player_shot_fields = sorted(
                name for name in player_columns
                if any(term in name.lower() for term in shot_terms)
            )

            print("=== AUDIT PARIS AUDACIEUX (LECTURE SEULE) ===")
            print("Buts : disponibles via matches.home_goals / away_goals.")
            print(f"Cartons - champs match : {match_card_fields or 'aucun'}")
            print(f"Cartons - champs joueurs : {player_card_fields or 'aucun'}")
            print(f"Tirs - champs match : {match_shot_fields or 'aucun'}")
            print(f"Tirs - champs joueurs : {player_shot_fields or 'aucun'}")

            if "player_match_stats" in {
                row[0] for row in cursor.execute(
                    """
                    SELECT table_name
                    FROM information_schema.tables
                    WHERE table_schema = 'public'
                      AND table_name = 'player_match_stats'
                    """
                ).fetchall()
            } and "minutes" in player_columns:
                shot_exprs = []
                for field in ("total_shots", "shots_on_target"):
                    if field in player_columns:
                        shot_exprs.extend([
                            f"COUNT(*) FILTER (WHERE minutes > 0 AND {field} IS NOT NULL)",
                            f"COUNT(*) FILTER (WHERE minutes > 0 AND {field} IS NULL)",
                        ])
                if shot_exprs:
                    cursor.execute(
                        "SELECT COUNT(*), "
                        + ", ".join(shot_exprs)
                        + " FROM public.player_match_stats"
                    )
                    values = cursor.fetchone()
                    print(f"Observations joueurs : {values[0]}")
                    offset = 1
                    for field in ("total_shots", "shots_on_target"):
                        if field in player_columns:
                            print(
                                f"{field}: connues minutes>0={values[offset]}, "
                                f"NULL minutes>0={values[offset + 1]}"
                            )
                            offset += 2
            print("Aucune donnée n'a été modifiée.")


if __name__ == "__main__":
    audit()
