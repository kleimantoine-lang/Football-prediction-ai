"""Read-only coverage report for recent OpenFootball seasons and goal scores.

Compares source fixtures with exact database identities for the five supported
leagues. It never inserts, updates, or deletes PostgreSQL rows.
"""
from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.import_openfootball_results import (
    COMPETITIONS,
    classify_match,
    fetch_season,
    load_team_lookup,
    resolve_team_id,
    season_labels,
)
from src.database.postgres import postgres_connection


START_SEASON = 2023
END_SEASON = 2026


def main() -> int:
    totals = Counter()
    print("COUVERTURE DES SAISONS RÉCENTES — LECTURE SEULE")
    print("Référence : fixtures OpenFootball comparées aux matchs PostgreSQL")
    print("Périmètre : Premier League, Bundesliga, Liga, Serie A, Ligue 1")
    print()

    with postgres_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION READ ONLY")
            team_lookup, team_rows = load_team_lookup(cursor)
            team_ids = {team_id for team_id, _name in team_rows}

            for competition, code in COMPETITIONS.items():
                for season in season_labels(START_SEASON, END_SEASON):
                    source_matches = fetch_season(code, season)
                    row = Counter()
                    row["source"] = len(source_matches)

                    for source_match in source_matches:
                        try:
                            from datetime import date
                            match_date = date.fromisoformat(str(source_match["date"])[:10])
                        except (KeyError, TypeError, ValueError):
                            row["invalid"] += 1
                            continue

                        home_id = resolve_team_id(
                            source_match.get("team1"), team_lookup, match_date, team_ids
                        )
                        away_id = resolve_team_id(
                            source_match.get("team2"), team_lookup, match_date, team_ids
                        )
                        if home_id is None or away_id is None or home_id == away_id:
                            row["unmapped"] += 1
                            continue

                        from scripts.import_openfootball_results import parse_final_score
                        score = parse_final_score(source_match)
                        if score is None:
                            row["source_without_score"] += 1
                        else:
                            row["source_with_score"] += 1
                        action, existing = classify_match(
                            cursor, competition, match_date, home_id, away_id, score
                        )
                        if action == "ambiguous":
                            row["ambiguous"] += 1
                        elif action == "insert":
                            row["missing"] += 1
                            if score is not None:
                                row["missing_finished"] += 1
                        elif action == "fill_score":
                            row["db_score_missing"] += 1
                            row["score_missing"] += 1
                        elif action == "score_conflict":
                            row["score_conflict"] += 1
                        else:
                            row["present"] += 1
                            if existing and existing[1] is not None and existing[2] is not None:
                                row["with_score"] += 1
                            elif score is not None:
                                row["db_score_missing"] += 1
                                row["score_missing"] += 1

                    label = f"{competition:<16} {season}"
                    print(
                        f"{label} | source={row['source']:>3} "
                        f"| présents={row['present']:>3} "
                        f"| avec_score={row['with_score']:>3} "
                        f"| à_ajouter={row['missing']:>3} "
                        f"| scores_source={row['source_with_score']:>3} "
                        f"| source_sans_score={row['source_without_score']:>3} "
                        f"| scores_DB_manquants={row['db_score_missing']:>2} "
                        f"| équipes_non_reconnues={row['unmapped']:>2} "
                        f"| conflits={row['score_conflict']:>2} "
                        f"| ambigus={row['ambiguous']:>2}"
                    )
                    totals.update(row)

    print()
    print("TOTAUX")
    for key in (
        "source", "present", "with_score", "source_with_score",
        "source_without_score", "missing", "missing_finished",
        "db_score_missing", "score_missing", "unmapped", "score_conflict",
        "ambiguous", "invalid",
    ):
        print(f"- {key}: {totals[key]}")
    print()
    print("Aucune donnée PostgreSQL modifiée.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
