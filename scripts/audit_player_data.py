#!/usr/bin/env python3
"""Audit API-Football player statistics coverage without modifying the app or database.

Run:
    python scripts/audit_player_data.py

Requires .streamlit/secrets.toml:
    [api]
    API_FOOTBALL_KEY = "..."

The script audits up to 50 finished matches per league (season 2024), persists
progress locally, distinguishes null/missing/zero, and limits each run to
60 API calls. It never writes secrets or changes application data.
"""
from __future__ import annotations

import csv
import json
import random
import sys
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
OUTPUT_DIR = ROOT / "data" / "player_data_audit"
SECRETS_FILE = ROOT / ".streamlit" / "secrets.toml"

BASE_URL = "https://v3.football.api-sports.io"
SEASON = 2024
MATCHES_PER_LEAGUE = 50
MAX_API_CALLS_PER_RUN = 60
REQUEST_DELAY_SECONDS = 7
LEAGUES = {
    "Premier League": 39,
    "Liga": 140,
    "Serie A": 135,
    "Bundesliga": 78,
    "Ligue 1": 61,
}
FIELDS = {
    "minutes": ("games", "minutes"),
    "total_shots": ("shots", "total"),
    "shots_on_target": ("shots", "on"),
    "goals": ("goals", "total"),
    "assists": ("goals", "assists"),
    "key_passes": ("passes", "key"),
    "total_passes": ("passes", "total"),
    "tackles": ("tackles", "total"),
}


def read_api_key() -> str:
    if not SECRETS_FILE.exists():
        raise RuntimeError(f"Fichier de configuration introuvable : {SECRETS_FILE}")
    with SECRETS_FILE.open("rb") as f:
        secrets = tomllib.load(f)
    key = secrets.get("api", {}).get("API_FOOTBALL_KEY")
    if not key:
        raise RuntimeError("Clé API absente de [api].API_FOOTBALL_KEY dans secrets.toml.")
    return str(key)


def api_get(path: str, params: dict[str, Any], api_key: str) -> dict[str, Any]:
    url = f"{BASE_URL}/{path}?{urlencode(params)}"
    req = Request(url, headers={"x-apisports-key": api_key, "User-Agent": "FootballPredictionAI-player-audit/1.0"})
    try:
        with urlopen(req, timeout=40) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        if exc.code == 429:
            raise RuntimeError("HTTP 429 : limite de requêtes atteinte. Relance le script plus tard, il reprendra automatiquement.") from exc
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Erreur API HTTP {exc.code}: {body[:500]}") from exc
    except (URLError, TimeoutError) as exc:
        raise RuntimeError(f"Erreur réseau : {exc}") from exc
    errors = payload.get("errors")
    if errors:
        raise RuntimeError(f"Erreur renvoyée par API-Football : {errors}")
    return payload


def nested(obj: dict[str, Any], *path: str) -> Any:
    current: Any = obj
    for part in path:
        if not isinstance(current, dict) or part not in current:
            return "MISSING"
        current = current[part]
    return current


def classify(value: Any) -> str:
    if value == "MISSING":
        return "missing"
    if value is None:
        return "null"
    if isinstance(value, (int, float)) and value == 0:
        return "zero"
    return "value"


def fixture_manifest(api_key: str, calls: list[int]) -> list[dict[str, Any]]:
    manifest_path = OUTPUT_DIR / "selected_fixtures.json"
    if manifest_path.exists():
        return json.loads(manifest_path.read_text(encoding="utf-8"))

    selected: list[dict[str, Any]] = []
    for league_name, league_id in LEAGUES.items():
        payload = api_get("fixtures", {"league": league_id, "season": SEASON, "status": "FT"}, api_key)
        calls[0] += 1
        fixtures = payload.get("response", [])
        if not fixtures:
            print(f"⚠️ Aucun match terminé renvoyé pour {league_name}.")
            continue
        fixtures.sort(key=lambda x: x.get("fixture", {}).get("date", ""))
        if len(fixtures) <= MATCHES_PER_LEAGUE:
            chosen = fixtures
        else:
            indexes = sorted({round(i * (len(fixtures) - 1) / (MATCHES_PER_LEAGUE - 1)) for i in range(MATCHES_PER_LEAGUE)})
            chosen = [fixtures[i] for i in indexes]
        for item in chosen:
            fixture = item.get("fixture", {})
            teams = item.get("teams", {})
            selected.append({
                "fixture_id": fixture.get("id"),
                "date": fixture.get("date"),
                "league": league_name,
                "league_id": league_id,
                "home": teams.get("home", {}).get("name"),
                "away": teams.get("away", {}).get("name"),
            })
        print(f"✓ {league_name}: {len(chosen)} matchs sélectionnés sur {len(fixtures)}.")
        if league_name != list(LEAGUES)[-1]:
            time.sleep(REQUEST_DELAY_SECONDS)

    if not selected:
        raise RuntimeError("Aucun match sélectionné. Vérifie la saison et les droits API.")
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(selected, ensure_ascii=False, indent=2), encoding="utf-8")
    return selected


def load_completed_ids(jsonl_path: Path) -> set[int]:
    completed: set[int] = set()
    if not jsonl_path.exists():
        return completed
    with jsonl_path.open("r", encoding="utf-8") as f:
        for line in f:
            try:
                row = json.loads(line)
                if row.get("fixture_id") is not None:
                    completed.add(int(row["fixture_id"]))
            except (json.JSONDecodeError, ValueError):
                continue
    return completed


def append_fixture_rows(path: Path, rows: list[dict[str, Any]]) -> None:
    # Build the complete fixture payload first, then append it in one write.
    block = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    with path.open("a", encoding="utf-8") as f:
        f.write(block)
        f.flush()


def build_report(jsonl_path: Path, manifest: list[dict[str, Any]], errors: list[dict[str, Any]]) -> None:
    totals: dict[str, Counter] = defaultdict(Counter)
    league_totals: dict[str, dict[str, Counter]] = defaultdict(lambda: defaultdict(Counter))
    player_count = 0
    fixtures_with_rows: set[int] = set()
    if jsonl_path.exists():
        with jsonl_path.open("r", encoding="utf-8") as f:
            for line in f:
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                player_count += 1
                fixtures_with_rows.add(int(row["fixture_id"]))
                league = row.get("league", "Inconnu")
                for field, status in row.get("field_status", {}).items():
                    totals[field][status] += 1
                    league_totals[league][field][status] += 1

    field_report = {}
    for field, counts in totals.items():
        denominator = sum(counts.values())
        field_report[field] = {
            "value": counts["value"],
            "zero": counts["zero"],
            "null": counts["null"],
            "missing": counts["missing"],
            "non_null_pct": round(100 * (counts["value"] + counts["zero"]) / denominator, 1) if denominator else None,
            "observations": denominator,
        }
    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "season": SEASON,
        "selected_fixtures": len(manifest),
        "fixtures_with_player_data": len(fixtures_with_rows),
        "players_observed": player_count,
        "fields": field_report,
        "by_league": {
            league: {
                field: {
                    "value": c["value"], "zero": c["zero"], "null": c["null"], "missing": c["missing"],
                    "non_null_pct": round(100 * (c["value"] + c["zero"]) / sum(c.values()), 1) if sum(c.values()) else None,
                    "observations": sum(c.values()),
                }
                for field, c in fields.items()
            }
            for league, fields in league_totals.items()
        },
        "errors": errors,
    }
    (OUTPUT_DIR / "audit_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    with (OUTPUT_DIR / "audit_report.csv").open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["league", "field", "value", "zero", "null", "missing", "non_null_pct", "observations"])
        for league, fields in report["by_league"].items():
            for field, data in fields.items():
                writer.writerow([league, field, data["value"], data["zero"], data["null"], data["missing"], data["non_null_pct"], data["observations"]])
        for field, data in field_report.items():
            writer.writerow(["TOTAL", field, data["value"], data["zero"], data["null"], data["missing"], data["non_null_pct"], data["observations"]])


def main() -> int:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    api_key = read_api_key()
    calls = [0]
    errors: list[dict[str, Any]] = []
    print("=== AUDIT DES STATISTIQUES JOUEURS ===")
    print(f"Saison : {SEASON} | Cible : {MATCHES_PER_LEAGUE} matchs par championnat")
    print("Les valeurs nulles et les zéros seront comptés séparément. Aucun secret ne sera affiché.")

    try:
        manifest = fixture_manifest(api_key, calls)
        jsonl_path = OUTPUT_DIR / "player_match_stats.jsonl"
        completed = load_completed_ids(jsonl_path)
        remaining = [m for m in manifest if int(m["fixture_id"]) not in completed]
        print(f"Matchs déjà audités : {len(completed)} | Restants : {len(remaining)}")
        print(f"Budget de cette exécution : {MAX_API_CALLS_PER_RUN} requêtes API maximum.")

        processed = 0
        for match in remaining:
            if calls[0] >= MAX_API_CALLS_PER_RUN:
                print("Budget de requêtes atteint pour cette session. Relance le script pour continuer.")
                break
            fixture_id = int(match["fixture_id"])
            try:
                payload = api_get("fixtures/players", {"fixture": fixture_id}, api_key)
                calls[0] += 1
                player_rows: list[dict[str, Any]] = []
                for team_block in payload.get("response", []):
                    team = team_block.get("team", {}).get("name")
                    for player_block in team_block.get("players", []):
                        player = player_block.get("player", {})
                        stats_list = player_block.get("statistics", [])
                        stats = stats_list[0] if stats_list else {}
                        values = {name: nested(stats, *path) for name, path in FIELDS.items()}
                        player_rows.append({
                            "fixture_id": fixture_id,
                            "date": match["date"],
                            "league": match["league"],
                            "home": match["home"],
                            "away": match["away"],
                            "team": team,
                            "player_id": player.get("id"),
                            "player_name": player.get("name"),
                            "position": nested(stats, "games", "position"),
                            "minutes": values["minutes"],
                            "raw_values": values,
                            "field_status": {name: classify(value) for name, value in values.items()},
                        })
                if player_rows:
                    append_fixture_rows(jsonl_path, player_rows)
                else:
                    errors.append({"fixture_id": fixture_id, "league": match["league"], "error": "Aucun joueur retourné par l'API"})
                processed += 1
                print(f"[{len(completed) + processed}/{len(manifest)}] {match['league']} | {match['home']} - {match['away']} | {len(player_rows)} joueurs")
            except RuntimeError as exc:
                errors.append({"fixture_id": fixture_id, "league": match["league"], "error": str(exc)})
                print(f"⚠️ Match {fixture_id}: {exc}")
                if "429" in str(exc):
                    break
            if calls[0] < MAX_API_CALLS_PER_RUN:
                time.sleep(REQUEST_DELAY_SECONDS)

        build_report(jsonl_path, manifest, errors)
        done = load_completed_ids(jsonl_path)
        print("\n=== BILAN ===")
        print(f"Requêtes API cette session : {calls[0]}")
        print(f"Matchs avec données joueurs : {len(done)} / {len(manifest)}")
        print(f"Joueurs enregistrés : {sum(1 for _ in jsonl_path.open(encoding='utf-8')) if jsonl_path.exists() else 0}")
        print(f"Rapport JSON : {OUTPUT_DIR / 'audit_report.json'}")
        print(f"Rapport CSV  : {OUTPUT_DIR / 'audit_report.csv'}")
        if len(done) < len(manifest):
            print("Audit incomplet : relance la même commande. Le script reprend où il s'est arrêté.")
        else:
            print("Audit terminé.")
        return 0
    except RuntimeError as exc:
        print(f"ERREUR : {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
