"""Import public-domain OpenFootball fixtures/results into local PostgreSQL.

The importer is deliberately conservative:
- dry-run by default; --apply is required to write;
- exact normalized team-name matching plus explicit, reviewed aliases (no fuzzy auto-mapping);
- no team creation, no date/team correction, no deletion;
- existing non-null scores are never overwritten;
- ambiguous or conflicting rows are reported and skipped.

Source data: https://github.com/openfootball/football.json (CC0 1.0).
"""
from __future__ import annotations

import argparse
import json
import re
from difflib import SequenceMatcher
import sys
import unicodedata
from collections import Counter
from datetime import date
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.database.postgres import postgres_connection

SOURCE_BASE = "https://raw.githubusercontent.com/openfootball/football.json/master"
COMPETITIONS = {
    "Premier League": "en.1",
    "Bundesliga": "de.1",
    "Liga": "es.1",
    "Serie A": "it.1",
    "Ligue 1": "fr.1",
}
DEFAULT_START_SEASON = 2015
DEFAULT_END_SEASON = 2026
TEAM_SUFFIXES = {"fc", "afc", "cf", "sc", "ac", "as", "club", "football", "futbol", "calcio"}

# Explicit source-name aliases. Targets are resolved only when unique in the DB.
TEAM_ALIASES = {
    "olympique marseille": "olympique de marseille",
    "stade rennais": "stade rennais fc 1901",
    "rc strasbourg": "rc strasbourg alsace",
    "estac troyes": "es troyes ac",
    "rc lens": "racing club de lens",
}

# These names normalize to duplicate DB keys. Resolve only in audited date windows.
TEAM_DATE_ID_RULES = {
    "bayern munchen": (
        (date(2015, 1, 1), date(2020, 6, 30), 2281),
        (date(2020, 7, 1), date(2035, 12, 31), 16741),
    ),
    "hull city": (
        (date(2016, 8, 1), date(2017, 6, 30), 2893),
        (date(2026, 8, 1), date(2027, 7, 31), 61415),
    ),
}


def normalize_team_name(value: str) -> str:
    """Normalize harmless spelling differences without fuzzy matching."""
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = text.casefold().replace("&", " and ")
    tokens = re.findall(r"[a-z0-9]+", text)
    while tokens and tokens[-1] in TEAM_SUFFIXES:
        tokens.pop()
    while tokens and tokens[0] in {"fc", "afc", "cf", "sc", "ac"}:
        tokens.pop(0)
    return " ".join(tokens)


def parse_final_score(match: dict) -> tuple[int, int] | None:
    score = match.get("score")
    if not isinstance(score, dict):
        return None
    full_time = score.get("ft")
    if (
        isinstance(full_time, list)
        and len(full_time) == 2
        and all(isinstance(value, int) and not isinstance(value, bool) and value >= 0 for value in full_time)
    ):
        return int(full_time[0]), int(full_time[1])
    return None


def season_labels(start_year: int, end_year: int) -> list[str]:
    if start_year < 1888 or end_year < start_year or end_year - start_year > 40:
        raise ValueError("Période de saisons invalide.")
    return [f"{year}-{str(year + 1)[-2:]}" for year in range(start_year, end_year + 1)]


def fetch_season(competition_code: str, season: str, source_base: str = SOURCE_BASE) -> list[dict]:
    url = f"{source_base.rstrip('/')}/{season}/{competition_code}.json"
    request = Request(url, headers={"User-Agent": "FootballPredictionAI/1.0"})
    try:
        with urlopen(request, timeout=30) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        if error.code == 404:
            return []
        raise RuntimeError(f"Source OpenFootball HTTP {error.code}: {url}") from error
    except (URLError, TimeoutError, json.JSONDecodeError) as error:
        raise RuntimeError(f"Impossible de lire la source OpenFootball {url}: {error}") from error
    matches = payload.get("matches") if isinstance(payload, dict) else None
    if not isinstance(matches, list):
        raise RuntimeError(f"Format JSON inattendu pour {url}")
    return matches


def load_team_lookup(cursor) -> tuple[dict[str, int], list[tuple[int, str]]]:
    cursor.execute("SELECT id, name FROM public.teams")
    lookup: dict[str, int] = {}
    team_rows: list[tuple[int, str]] = []
    ambiguous: set[str] = set()
    for team_id, name in cursor.fetchall():
        team_rows.append((int(team_id), str(name)))
        key = normalize_team_name(name)
        if not key:
            continue
        if key in lookup:
            ambiguous.add(key)
        else:
            lookup[key] = int(team_id)
    for key in ambiguous:
        lookup.pop(key, None)
    return lookup, team_rows


def resolve_team_id(
    name: str,
    team_lookup: dict[str, int],
    match_date: date | None = None,
    team_ids: set[int] | None = None,
) -> int | None:
    key = normalize_team_name(name)
    if match_date is not None and key in TEAM_DATE_ID_RULES:
        for start_date, end_date, team_id in TEAM_DATE_ID_RULES[key]:
            if start_date <= match_date <= end_date:
                return team_id if team_ids is None or team_id in team_ids else None
        return None
    target_key = normalize_team_name(TEAM_ALIASES.get(key, ""))
    if target_key:
        return team_lookup.get(target_key)
    return team_lookup.get(key)


def suggest_team_candidates(name: str, team_rows: list[tuple[int, str]], limit: int = 5) -> list[tuple[int, str, float]]:
    source_key = normalize_team_name(name)
    ranked = []
    for team_id, team_name in team_rows:
        ratio = SequenceMatcher(None, source_key, normalize_team_name(team_name)).ratio()
        ranked.append((team_id, team_name, ratio))
    return sorted(ranked, key=lambda item: item[2], reverse=True)[:limit]


def classify_match(cursor, competition: str, match_date: date, home_id: int, away_id: int, score):
    cursor.execute(
        """
        SELECT id, home_goals, away_goals, status
        FROM public.matches
        WHERE competition = %s
          AND match_date = %s
          AND home_team_id = %s
          AND away_team_id = %s
        ORDER BY id
        """,
        (competition, match_date, home_id, away_id),
    )
    rows = cursor.fetchall()
    if len(rows) > 1:
        return "ambiguous", None
    if not rows:
        return "insert", None
    row = rows[0]
    old_home, old_away = row[1], row[2]
    if score is None:
        return "exists", row
    if old_home is None and old_away is None:
        return "fill_score", row
    if (old_home, old_away) == score:
        return "exists", row
    return "score_conflict", row


def import_data(*, apply: bool, start_year: int, end_year: int, source_base: str = SOURCE_BASE) -> Counter:
    counts: Counter = Counter()
    unmapped_names: Counter = Counter()
    with postgres_connection() as connection:
        with connection.cursor() as cursor:
            team_lookup, team_rows = load_team_lookup(cursor)
            team_ids = {team_id for team_id, _name in team_rows}
            if not team_lookup:
                raise RuntimeError("Aucune équipe exploitable trouvée dans public.teams.")

            for competition, code in COMPETITIONS.items():
                for season in season_labels(start_year, end_year):
                    source_matches = fetch_season(code, season, source_base)
                    if not source_matches:
                        counts["source_file_missing_or_empty"] += 1
                        continue

                    for source_match in source_matches:
                        try:
                            match_date = date.fromisoformat(str(source_match["date"])[:10])
                        except (KeyError, TypeError, ValueError):
                            counts["invalid_date"] += 1
                            continue

                        home_name = source_match.get("team1")
                        away_name = source_match.get("team2")
                        home_id = resolve_team_id(home_name, team_lookup, match_date, team_ids)
                        away_id = resolve_team_id(away_name, team_lookup, match_date, team_ids)
                        if home_id is None or away_id is None or home_id == away_id:
                            counts["unmapped_team"] += 1
                            if home_id is None:
                                unmapped_names[f"DOMICILE: {home_name}"] += 1
                            if away_id is None:
                                unmapped_names[f"EXTÉRIEUR: {away_name}"] += 1
                            if home_id is not None and away_id is not None and home_id == away_id:
                                counts["same_team_after_normalization"] += 1
                            continue

                        score = parse_final_score(source_match)
                        action, existing = classify_match(
                            cursor, competition, match_date, home_id, away_id, score
                        )
                        counts[action] += 1
                        if action == "insert":
                            counts["insert_finished" if score is not None else "insert_scheduled"] += 1

                        if not apply:
                            continue

                        if action == "insert":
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
                            counts["inserted"] += 1
                        elif action == "fill_score":
                            cursor.execute(
                                """
                                UPDATE public.matches
                                SET home_goals = %s, away_goals = %s, status = 'finished'
                                WHERE id = %s
                                  AND home_goals IS NULL AND away_goals IS NULL
                                """,
                                (score[0], score[1], existing[0]),
                            )
                            counts["scores_filled"] += cursor.rowcount

                    if apply:
                        connection.commit()

    counts["_unmapped_names"] = unmapped_names
    counts["_team_rows"] = team_rows
    return counts


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Appliquer les insertions et compléments de scores.")
    parser.add_argument("--start-season", type=int, default=DEFAULT_START_SEASON)
    parser.add_argument("--end-season", type=int, default=DEFAULT_END_SEASON)
    parser.add_argument("--source-base", default=SOURCE_BASE)
    args = parser.parse_args()

    counts = import_data(
        apply=args.apply,
        start_year=args.start_season,
        end_year=args.end_season,
        source_base=args.source_base,
    )
    mode = "IMPORT APPLIQUÉ" if args.apply else "SIMULATION — AUCUNE ÉCRITURE"
    print(f"\n{mode}")
    unmapped_names = counts.pop("_unmapped_names", Counter())
    team_rows = counts.pop("_team_rows", [])
    for key in ("exists", "insert", "insert_finished", "insert_scheduled", "fill_score", "score_conflict", "ambiguous", "unmapped_team", "same_team_after_normalization", "invalid_date", "source_file_missing_or_empty", "inserted", "scores_filled"):
        print(f"- {key}: {counts.get(key, 0)}")
    if unmapped_names:
        print("\nÉQUIPES NON RECONNUES (fréquence par nom et côté) :")
        for name, frequency in unmapped_names.most_common(100):
            raw_name = name.split(": ", 1)[-1]
            candidates = suggest_team_candidates(raw_name, team_rows)
            formatted = ", ".join(f"#{team_id} {team} ({score:.0%})" for team_id, team, score in candidates)
            print(f"- {name}: {frequency} | candidats à vérifier : {formatted}")
        if len(unmapped_names) > 100:
            print(f"- ... {len(unmapped_names) - 100} autres variantes")
    if not args.apply:
        print("\nPour appliquer exactement ce périmètre : relancer avec --apply.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
