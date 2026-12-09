#!/usr/bin/env python3
"""Cross-check player goal/assist nulls against API-Football fixture events.

This is a read-only audit. It never writes to the app or Supabase.
It reads data/player_data_audit/player_match_stats.jsonl and writes only to
data/player_event_audit/. Nulls are never converted to zero.

Run:
    python scripts/audit_player_events.py
    python scripts/audit_player_events.py --max-calls 10 --delay 8
    python scripts/audit_player_events.py --sample-size 50

Requires the same local .streamlit/secrets.toml as audit_player_data.py.
API-Football Free users should keep the request budget conservative.
"""
from __future__ import annotations

import argparse
import csv
import json
import time
import tomllib
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent.parent
INPUT_FILE = ROOT / "data" / "player_data_audit" / "player_match_stats.jsonl"
SECRETS_FILE = ROOT / ".streamlit" / "secrets.toml"
OUTPUT_DIR = ROOT / "data" / "player_event_audit"
EVENTS_FILE = OUTPUT_DIR / "fixture_events.jsonl"
PLAYER_REPORT = OUTPUT_DIR / "player_event_comparison.csv"
FIXTURE_REPORT = OUTPUT_DIR / "fixture_event_comparison.csv"
SUMMARY_FILE = OUTPUT_DIR / "audit_summary.json"
BASE_URL = "https://v3.football.api-sports.io"


def read_api_key() -> str:
    if not SECRETS_FILE.exists():
        raise RuntimeError(f"Configuration introuvable : {SECRETS_FILE}")
    with SECRETS_FILE.open("rb") as handle:
        secrets = tomllib.load(handle)
    key = secrets.get("api", {}).get("API_FOOTBALL_KEY")
    if not key:
        raise RuntimeError("Clé absente de [api].API_FOOTBALL_KEY dans secrets.toml.")
    return str(key)


def api_get_events(fixture_id: int, api_key: str) -> dict[str, Any]:
    query = urlencode({"fixture": fixture_id})
    request = Request(
        f"{BASE_URL}/fixtures/events?{query}",
        headers={"x-apisports-key": api_key, "User-Agent": "FootballPredictionAI-player-event-audit/1.0"},
    )
    try:
        with urlopen(request, timeout=40) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        if exc.code == 429:
            raise RuntimeError("HTTP 429 : limite API atteinte. Relance plus tard, la progression est conservée.") from exc
        raise RuntimeError(f"Erreur API HTTP {exc.code}: {body[:400]}") from exc
    except (URLError, TimeoutError) as exc:
        raise RuntimeError(f"Erreur réseau : {exc}") from exc
    if payload.get("errors"):
        raise RuntimeError(f"Erreur API-Football : {payload['errors']}")
    return payload


def load_player_rows() -> list[dict[str, Any]]:
    if not INPUT_FILE.exists():
        raise RuntimeError(f"Fichier d'audit introuvable : {INPUT_FILE}")
    rows: list[dict[str, Any]] = []
    with INPUT_FILE.open("r", encoding="utf-8") as handle:
        for line in handle:
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if row.get("fixture_id") is not None:
                rows.append(row)
    if not rows:
        raise RuntimeError("Aucune ligne joueur trouvée dans l'audit initial.")
    return rows


def select_fixture_sample(rows: list[dict[str, Any]], sample_size: int) -> list[int]:
    """Prioritize every fixture containing a played player with null assists.

    Then add positive goal/assist control fixtures, followed by a deterministic
    spread of fixtures with null goal observations. This is a targeted sample,
    not a random or season-representative sample.
    """
    grouped: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        if isinstance(row.get("minutes"), (int, float)) and row["minutes"] > 0:
            grouped[int(row["fixture_id"])].append(row)

    null_assist = sorted(
        fixture_id for fixture_id, players in grouped.items()
        if any(p.get("raw_values", {}).get("assists") is None for p in players)
    )
    controls = sorted(
        fixture_id for fixture_id, players in grouped.items()
        if any(
            (isinstance(p.get("raw_values", {}).get("assists"), (int, float)) and p["raw_values"]["assists"] > 0)
            or (isinstance(p.get("raw_values", {}).get("goals"), (int, float)) and p["raw_values"]["goals"] > 0)
            for p in players
        )
    )
    null_goals = sorted(
        fixture_id for fixture_id, players in grouped.items()
        if any(p.get("raw_values", {}).get("goals") is None for p in players)
    )
    chosen: list[int] = []
    for pool in (null_assist, controls, null_goals):
        for fixture_id in pool:
            if fixture_id not in chosen:
                chosen.append(fixture_id)
                if len(chosen) >= sample_size:
                    return chosen
    return chosen


def load_completed() -> set[int]:
    completed: set[int] = set()
    if EVENTS_FILE.exists():
        with EVENTS_FILE.open("r", encoding="utf-8") as handle:
            for line in handle:
                try:
                    completed.add(int(json.loads(line)["fixture_id"]))
                except (ValueError, KeyError, json.JSONDecodeError):
                    continue
    return completed


def normalize_event(event: dict[str, Any]) -> dict[str, Any]:
    time_data = event.get("time") or {}
    team = event.get("team") or {}
    player = event.get("player") or {}
    assist = event.get("assist") or {}
    return {
        "elapsed": time_data.get("elapsed"),
        "extra": time_data.get("extra"),
        "team_id": team.get("id"),
        "team_name": team.get("name"),
        "type": event.get("type"),
        "detail": event.get("detail"),
        "player_id": player.get("id"),
        "player_name": player.get("name"),
        "assist_id": assist.get("id"),
        "assist_name": assist.get("name"),
        "comments": event.get("comments"),
    }


def append_jsonl(path: Path, item: dict[str, Any]) -> None:
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(item, ensure_ascii=False) + "\n")
        handle.flush()


def compare_rows(rows: list[dict[str, Any]], event_records: dict[int, dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    grouped: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        if isinstance(row.get("minutes"), (int, float)) and row["minutes"] > 0:
            grouped[int(row["fixture_id"])].append(row)

    player_results: list[dict[str, Any]] = []
    fixture_results: list[dict[str, Any]] = []
    for fixture_id, players in grouped.items():
        record = event_records.get(fixture_id)
        if not record:
            continue
        events = record.get("events", [])
        goal_events = [
            e for e in events
            if e.get("type") == "Goal" and e.get("detail") != "Own Goal" and e.get("player_id") is not None
        ]
        assist_events = [e for e in events if e.get("type") == "Goal" and e.get("assist_id") is not None]
        goals_by_player = Counter(int(e["player_id"]) for e in goal_events)
        assists_by_player = Counter(int(e["assist_id"]) for e in assist_events)
        fixture_results.append({
            "fixture_id": fixture_id,
            "league": players[0].get("league"),
            "home": players[0].get("home"),
            "away": players[0].get("away"),
            "api_home_score": record.get("home_score"),
            "api_away_score": record.get("away_score"),
            "event_goal_count_including_own_goals": sum(1 for e in events if e.get("type") == "Goal"),
            "event_player_goal_count_excluding_own_goals": sum(goals_by_player.values()),
            "event_assist_count": sum(assists_by_player.values()),
            "events_returned": len(events),
        })
        for row in players:
            player_id = row.get("player_id")
            if player_id is None:
                continue
            player_id = int(player_id)
            raw = row.get("raw_values", {})
            api_goals = raw.get("goals")
            api_assists = raw.get("assists")
            event_goals = goals_by_player[player_id]
            event_assists = assists_by_player[player_id]

            def status(api_value: Any, event_count: int) -> str:
                if api_value is None:
                    return "NULL_CONTRADICTED_BY_EVENT" if event_count > 0 else "NULL_UNRESOLVED"
                if isinstance(api_value, (int, float)):
                    return "MATCH" if int(api_value) == event_count else "COUNT_MISMATCH"
                return "UNEXPECTED_API_VALUE"

            player_results.append({
                "fixture_id": fixture_id,
                "date": row.get("date"),
                "league": row.get("league"),
                "home": row.get("home"),
                "away": row.get("away"),
                "team": row.get("team"),
                "player_id": player_id,
                "player_name": row.get("player_name"),
                "position": row.get("position"),
                "minutes": row.get("minutes"),
                "api_goals": api_goals,
                "event_goals_excluding_own_goals": event_goals,
                "goals_check": status(api_goals, event_goals),
                "api_assists": api_assists,
                "event_assists": event_assists,
                "assists_check": status(api_assists, event_assists),
            })
    return player_results, fixture_results


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit ciblé des nulls buts/passes décisives via les événements.")
    parser.add_argument("--max-calls", type=int, default=20, help="Nombre maximum d'appels API pendant cette exécution (défaut : 20).")
    parser.add_argument("--delay", type=float, default=7.0, help="Pause entre les appels API en secondes (défaut : 7).")
    parser.add_argument("--sample-size", type=int, default=40, help="Nombre total de matchs dans l'échantillon ciblé (défaut : 40).")
    args = parser.parse_args()
    if args.max_calls < 1 or args.sample_size < 1 or args.delay < 0:
        parser.error("--max-calls et --sample-size doivent être >= 1 ; --delay doit être >= 0.")

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    try:
        api_key = read_api_key()
        rows = load_player_rows()
        selected = select_fixture_sample(rows, args.sample_size)
        completed = load_completed()
        pending = [fixture_id for fixture_id in selected if fixture_id not in completed]
        print("=== AUDIT DES ÉVÉNEMENTS JOUEURS ===")
        print(f"Lignes joueur initiales : {len(rows)}")
        print(f"Échantillon ciblé : {len(selected)} matchs | déjà récupérés : {len(completed & set(selected))}")
        print(f"Appels autorisés cette exécution : {args.max_calls} | pause : {args.delay:g}s")
        calls = 0
        for fixture_id in pending:
            if calls >= args.max_calls:
                break
            try:
                payload = api_get_events(fixture_id, api_key)
                fixture_data = payload.get("response", [])
                fixture_info = payload.get("parameters", {})
                # /fixtures/events returns event rows; final score is obtained from the
                # corresponding fixture object in the original match dataset when available.
                normalized = [normalize_event(event) for event in fixture_data]
                append_jsonl(EVENTS_FILE, {
                    "fixture_id": fixture_id,
                    "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
                    "events": normalized,
                    "response_count": len(fixture_data),
                    "api_errors": payload.get("errors"),
                    "parameters": fixture_info,
                })
                calls += 1
                print(f"✓ {fixture_id}: {len(normalized)} événements récupérés ({calls}/{args.max_calls}).")
            except RuntimeError as exc:
                print(f"⚠️ Match {fixture_id}: {exc}")
                if "429" in str(exc):
                    break
            if calls < args.max_calls and args.delay:
                time.sleep(args.delay)

        event_records: dict[int, dict[str, Any]] = {}
        if EVENTS_FILE.exists():
            with EVENTS_FILE.open("r", encoding="utf-8") as handle:
                for line in handle:
                    try:
                        item = json.loads(line)
                        event_records[int(item["fixture_id"])] = item
                    except (ValueError, KeyError, json.JSONDecodeError):
                        continue
        player_report, fixture_report = compare_rows(rows, event_records)
        write_csv(PLAYER_REPORT, player_report)
        write_csv(FIXTURE_REPORT, fixture_report)
        goal_counts = Counter(row["goals_check"] for row in player_report)
        assist_counts = Counter(row["assists_check"] for row in player_report)
        summary = {
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            "input_file": str(INPUT_FILE.relative_to(ROOT)),
            "sample_size_requested": args.sample_size,
            "selected_fixtures": len(selected),
            "fixtures_with_events": len(event_records.keys() & set(selected)),
            "pending_fixtures": len([x for x in selected if x not in event_records]),
            "api_calls_this_run": calls,
            "players_compared": len(player_report),
            "goals_check_counts": dict(goal_counts),
            "assists_check_counts": dict(assist_counts),
            "null_interpretation": (
                "A null contradicted by a positive event is demonstrably incomplete for that player/match. "
                "A null with no corresponding event remains unresolved; absence of an event alone does not "
                "prove that null means zero. Shot totals and shots on target cannot be validated by this "
                "goal-event endpoint and remain unresolved."
            ),
        }
        SUMMARY_FILE.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        print("\n=== BILAN ===")
        print(f"Matchs événements : {summary['fixtures_with_events']} / {len(selected)}")
        print(f"Joueurs comparés : {len(player_report)}")
        print(f"Contrôle buts : {dict(goal_counts)}")
        print(f"Contrôle passes décisives : {dict(assist_counts)}")
        print(f"Rapport : {PLAYER_REPORT}")
        print(f"Synthèse : {SUMMARY_FILE}")
        if summary["pending_fixtures"]:
            print("Échantillon incomplet : relance la même commande, le script reprend automatiquement.")
        return 0
    except RuntimeError as exc:
        print(f"ERREUR : {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
