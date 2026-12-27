"""Read-only identity audit for duplicate-looking team rows.

This script never changes PostgreSQL. It compares selected team IDs using
country, API-Football identity, and linked match history.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.database.postgres import postgres_connection

TARGETS = {
    "Bayern": [2281, 16741],
    "Hull City": [2893, 61415],
    "Lens": [66439],
    "Gazélec candidate (AC Ajaccio)": [67068],
}


def main() -> int:
    with postgres_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION READ ONLY")
            print("AUDIT IDENTITÉ ÉQUIPES — LECTURE SEULE")
            print("Aucune écriture PostgreSQL : OUI")
            for label, team_ids in TARGETS.items():
                print(f"\n=== {label} ===")
                cursor.execute(
                    """
                    SELECT t.id, t.name, t.country, t.api_team_id,
                           COUNT(DISTINCT mh.id) AS home_matches,
                           COUNT(DISTINCT ma.id) AS away_matches,
                           MIN(m.match_date) AS first_match,
                           MAX(m.match_date) AS last_match
                    FROM public.teams t
                    LEFT JOIN public.matches mh ON mh.home_team_id = t.id
                    LEFT JOIN public.matches ma ON ma.away_team_id = t.id
                    LEFT JOIN public.matches m
                      ON m.id = mh.id OR m.id = ma.id
                    WHERE t.id = ANY(%s)
                    GROUP BY t.id, t.name, t.country, t.api_team_id
                    ORDER BY t.id
                    """,
                    (team_ids,),
                )
                rows = cursor.fetchall()
                if not rows:
                    print("Aucune ligne trouvée pour ces IDs.")
                    continue
                for row in rows:
                    team_id, name, country, api_id, home_count, away_count, first_date, last_date = row
                    print(
                        f"ID={team_id} | nom={name} | pays={country} | "
                        f"api_team_id={api_id} | domicile={home_count} | "
                        f"extérieur={away_count} | période={first_date} -> {last_date}"
                    )
                    cursor.execute(
                        """
                        SELECT m.id, m.competition, m.match_date,
                               h.name, a.name, m.home_goals, m.away_goals, m.status
                        FROM public.matches m
                        JOIN public.teams h ON h.id = m.home_team_id
                        JOIN public.teams a ON a.id = m.away_team_id
                        WHERE m.home_team_id = %s OR m.away_team_id = %s
                        ORDER BY m.match_date DESC, m.id DESC
                        LIMIT 5
                        """,
                        (team_id, team_id),
                    )
                    for match in cursor.fetchall():
                        print(
                            "  MATCH "
                            f"#{match[0]} | {match[1]} | {match[2]} | "
                            f"{match[3]} {match[5]}-{match[6]} {match[4]} | {match[7]}"
                        )
            connection.rollback()
    print("\nAudit terminé. Aucune donnée modifiée.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
