"""Synchronise 2026/27 fixtures and final scores from Open-Matchday.

All ten CSV files are validated before database writes. A plain invocation
runs in dry-run mode; --apply is required to modify PostgreSQL.
"""
from __future__ import annotations

import argparse
import csv
import io
import sys
from collections import Counter
from datetime import date, datetime
from urllib.request import Request, urlopen
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from src.database.postgres import postgres_connection
from scripts.audit_open_matchday import (
    BASE_URL,
    COMPETITIONS,
    SEASON,
    canonical_team,
    load_team_index,
)

SEASON_START = date(2026, 7, 1)
SEASON_END = date(2027, 7, 1)
REQUIRED_RESULTS = {"date", "home", "away", "ft_home", "ft_away"}
REQUIRED_FIXTURES = {"date", "time", "home", "away"}
USER_AGENT = "FootballPredictionAI/1.0"


def download_rows(url: str) -> list[dict[str, str]]:
    request = Request(url, headers={"User-Agent": USER_AGENT})
    with urlopen(request, timeout=40) as response:
        payload = response.read().decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(payload))
    if not reader.fieldnames:
        raise RuntimeError(f"CSV vide ou sans en-tête : {url}")
    return list(reader)


def load_source_data() -> dict[str, dict[str, list[dict[str, str]]]]:
    """Download and validate every required CSV before any database write."""
    data: dict[str, dict[str, list[dict[str, str]]]] = {}
    for competition, folder in COMPETITIONS.items():
        data[competition] = {}
        for kind, required in (
            ("results", REQUIRED_RESULTS),
            ("fixtures", REQUIRED_FIXTURES),
        ):
            url = f"{BASE_URL}/{folder}/{kind}_{SEASON}.csv"
            rows = download_rows(url)
            if not rows:
                raise RuntimeError(f"Fichier {kind} vide pour {competition}.")
            missing = required - set(rows[0].keys())
            if missing:
                raise RuntimeError(
                    f"Colonnes manquantes dans {competition}/{kind} : {sorted(missing)}"
                )
            data[competition][kind] = rows
    return data


def parse_match_date(value: str) -> date:
    try:
        parsed = date.fromisoformat(str(value).strip())
    except (TypeError, ValueError) as error:
        raise ValueError(f"Date invalide : {value!r}") from error
    if not SEASON_START <= parsed < SEASON_END:
        raise ValueError(f"Date hors saison {SEASON} : {parsed}")
    return parsed


def parse_score(home: str, away: str) -> tuple[int, int]:
    try:
        home_goals, away_goals = int(str(home).strip()), int(str(away).strip())
    except (TypeError, ValueError) as error:
        raise ValueError("Score final absent ou invalide") from error
    if home_goals < 0 or away_goals < 0:
        raise ValueError("Un score ne peut pas être négatif")
    return home_goals, away_goals


def choose_candidate(candidates, source_date: date):
    """Return (decision, candidate); never guess across a large date gap."""
    close = [
        item for item in candidates
        if abs((item[1] - source_date).days) <= 2
    ]
    if len(close) == 1:
        return "matched", close[0]
    if len(close) > 1:
        return "ambiguous", None
    if candidates:
        return "date_mismatch", None
    return "new", None


def resolve_source_team(name: str, team_index):
    return team_index.get(canonical_team(name), [])


def find_existing_match(cursor, competition, home_id, away_id, match_date):
    cursor.execute(
        """
        SELECT id, match_date, home_goals, away_goals, status
        FROM public.matches
        WHERE competition = %s
          AND home_team_id = %s
          AND away_team_id = %s
          AND match_date >= %s
          AND match_date < %s
        ORDER BY match_date, id
        """,
        (competition, home_id, away_id, SEASON_START, SEASON_END),
    )
    candidates = cursor.fetchall()
    return choose_candidate(candidates, match_date)


def upsert_source_match(
    cursor, competition, row, kind, team_index, today, dry_run=False,
    detail_rows=None,
) -> str:
    try:
        match_date = parse_match_date(row.get("date", ""))
    except ValueError:
        return "invalid"

    if kind == "fixtures" and match_date < today:
        return "past_fixture_ignored"

    home_matches = resolve_source_team(row.get("home", ""), team_index)
    away_matches = resolve_source_team(row.get("away", ""), team_index)
    if len(home_matches) != 1 or len(away_matches) != 1:
        return "unmapped"

    home_id, away_id = home_matches[0][0], away_matches[0][0]
    decision, existing = find_existing_match(
        cursor, competition, home_id, away_id, match_date
    )
    if decision not in {"matched", "new"}:
        return decision

    score = None
    if kind == "results":
        try:
            score = parse_score(row.get("ft_home", ""), row.get("ft_away", ""))
        except ValueError:
            return "invalid"

    if decision == "new":
        if dry_run:
            if detail_rows is not None:
                detail_rows.append({
                    "action": "INSERTION",
                    "source_type": kind,
                    "competition": competition,
                    "date_source": match_date.isoformat(),
                    "home": row.get("home", ""),
                    "away": row.get("away", ""),
                    "match_id": "",
                    "date_db": "",
                    "date_delta_days": "",
                    "old_status": "",
                    "new_status": "finished" if score is not None else "scheduled",
                    "old_score": "",
                    "new_score": f"{score[0]}-{score[1]}" if score is not None else "",
                    "reason": "Aucun match correspondant dans PostgreSQL pour cette saison.",
                })
            return "would_insert"
        goals = score if score is not None else (None, None)
        status = "finished" if score is not None else "scheduled"
        cursor.execute(
            """
            INSERT INTO public.matches
                (competition, match_date, home_team_id, away_team_id,
                 home_goals, away_goals, status)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (
                competition, match_date, home_id, away_id,
                goals[0], goals[1], status,
            ),
        )
        return "inserted"

    match_id, old_date, old_home, old_away, old_status = existing
    if score is not None:
        if old_home is not None and old_away is not None:
            if (int(old_home), int(old_away)) != score:
                if dry_run and detail_rows is not None:
                    detail_rows.append({
                        "action": "CONFLIT_SCORE",
                        "source_type": kind,
                        "competition": competition,
                        "date_source": match_date.isoformat(),
                        "home": row.get("home", ""),
                        "away": row.get("away", ""),
                        "match_id": match_id,
                        "date_db": old_date.isoformat() if old_date else "",
                        "date_delta_days": (match_date - old_date).days if old_date else "",
                        "old_status": old_status,
                        "new_status": "finished",
                        "old_score": f"{old_home}-{old_away}",
                        "new_score": f"{score[0]}-{score[1]}",
                        "reason": "Le score source diffère d'un score déjà enregistré : aucune modification autorisée.",
                    })
                return "score_conflict"
            if old_status == "finished" and old_date == match_date:
                return "unchanged"
        if dry_run:
            if detail_rows is not None:
                detail_rows.append({
                    "action": "MISE_A_JOUR",
                    "source_type": kind,
                    "competition": competition,
                    "date_source": match_date.isoformat(),
                    "home": row.get("home", ""),
                    "away": row.get("away", ""),
                    "match_id": match_id,
                    "date_db": old_date.isoformat() if old_date else "",
                    "date_delta_days": (match_date - old_date).days if old_date else "",
                    "old_status": old_status,
                    "new_status": "finished",
                    "old_score": f"{old_home}-{old_away}" if old_home is not None and old_away is not None else "",
                    "new_score": f"{score[0]}-{score[1]}",
                    "reason": "Score source disponible ; score DB absent, statut à finaliser ou date à aligner.",
                })
            return "would_update"
        cursor.execute(
            """
            UPDATE public.matches
            SET match_date = %s, home_goals = %s, away_goals = %s,
                status = 'finished'
            WHERE id = %s
            """,
            (match_date, score[0], score[1], match_id),
        )
        return "updated"

    # Fixture data must never downgrade a finished match or erase a score.
    if old_status == "finished" or (old_home is not None and old_away is not None):
        return "unchanged"
    if old_date == match_date and str(old_status).lower() == "scheduled":
        return "unchanged"
    if dry_run:
        if detail_rows is not None:
            detail_rows.append({
                "action": "MISE_A_JOUR",
                "source_type": kind,
                "competition": competition,
                "date_source": match_date.isoformat(),
                "home": row.get("home", ""),
                "away": row.get("away", ""),
                "match_id": match_id,
                "date_db": old_date.isoformat() if old_date else "",
                "date_delta_days": (match_date - old_date).days if old_date else "",
                "old_status": old_status,
                "new_status": "scheduled",
                "old_score": "",
                "new_score": "",
                "reason": "Calendrier source différent ; match non terminé et sans score enregistré.",
            })
        return "would_update"
    cursor.execute(
        """
        UPDATE public.matches
        SET match_date = %s, status = 'scheduled'
        WHERE id = %s
        """,
        (match_date, match_id),
    )
    return "updated"


def sync_open_matchday(dry_run: bool = False) -> dict[str, int]:
    today = date.today()
    print(f"Source : Open-Matchday | saison {SEASON} | dry-run={dry_run}")
    print("Téléchargement et validation des 10 fichiers CSV...")
    source_data = load_source_data()

    totals: Counter[str] = Counter()
    detail_rows: list[dict[str, object]] = []
    with postgres_connection() as connection:
        with connection.cursor() as cursor:
            team_index = load_team_index(cursor)
            if not team_index:
                raise RuntimeError("Aucune équipe trouvée dans public.teams.")

            for competition, kinds in source_data.items():
                for kind in ("results", "fixtures"):
                    for row in kinds[kind]:
                        outcome = upsert_source_match(
                            cursor, competition, row, kind, team_index, today, dry_run,
                            detail_rows=detail_rows if dry_run else None,
                        )
                        totals[f"{kind}_{outcome}"] += 1
                print(f"{competition} : résultats et calendrier traités")

        if dry_run:
            connection.rollback()
        else:
            connection.commit()

    print("BILAN OPEN-MATCHDAY")
    for key in sorted(totals):
        print(f"- {key}: {totals[key]}")
    if dry_run:
        if detail_rows:
            report_dir = Path.home() / "AppData" / "Local" / "FootballPredictionAI" / "reports"
            report_dir.mkdir(parents=True, exist_ok=True)
            report_path = report_dir / (
                f"open_matchday_dry_run_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
            )
            with report_path.open("w", newline="", encoding="utf-8-sig") as report_file:
                writer = csv.DictWriter(report_file, fieldnames=list(detail_rows[0].keys()), delimiter=";")
                writer.writeheader()
                writer.writerows(detail_rows)
            print(f"Rapport détaillé : {report_path}")
            print(f"Lignes détaillées : {len(detail_rows)} (insertions, mises à jour et conflits de score)")
        else:
            print("Aucune insertion, mise à jour ou conflit à détailler.")
        print("Simulation terminée : aucune écriture PostgreSQL effectuée.")
    else:
        print("Synchronisation terminée. Historique des prédictions conservé.")
    return dict(totals)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Synchronise les cinq championnats depuis Open-Matchday."
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--apply",
        action="store_true",
        help="Applique réellement les données Open-Matchday dans PostgreSQL.",
    )
    mode.add_argument(
        "--dry-run",
        action="store_true",
        help="Simule les opérations sans modifier PostgreSQL (mode par défaut).",
    )
    args = parser.parse_args()
    # Safe by default: a plain invocation is always a dry-run.
    dry_run = not args.apply
    sync_open_matchday(dry_run=dry_run)

    if args.apply:
        from scripts.generate_daily_predictions import generate_missing_predictions

        with postgres_connection() as connection:
            generated = generate_missing_predictions(connection)
        print(f"Prédictions automatiques : {generated}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
