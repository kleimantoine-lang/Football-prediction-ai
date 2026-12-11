#!/usr/bin/env python3
"""Inspect a known API-Football fixture through the shared quota manager."""
from __future__ import annotations

import json
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.api.football import api_get

SECRETS_FILE = ROOT / ".streamlit" / "secrets.toml"
FIXTURE_ID = 1208021


def main() -> int:
    if not SECRETS_FILE.exists():
        raise RuntimeError(f"Fichier de configuration introuvable : {SECRETS_FILE}")

    with SECRETS_FILE.open("rb") as file:
        secrets = tomllib.load(file)

    api_key = secrets.get("api", {}).get("API_FOOTBALL_KEY")
    if not api_key:
        raise RuntimeError("Clé absente de [api].API_FOOTBALL_KEY dans secrets.toml.")

    data = api_get(
        "fixtures/players",
        {"fixture": FIXTURE_ID},
        str(api_key),
        user_agent="FootballPredictionAI-api-smoke-test/1.0",
    )

    print("\\n=== STRUCTURE BRUTE DES STATISTIQUES ===")
    for team in data.get("response", []):
        for player in team.get("players", []):
            profile = player.get("player", {})
            if profile.get("name") in {"Casemiro", "André Onana", "Amad Diallo"}:
                print("\\nJOUEUR :", profile.get("name"))
                print(json.dumps(
                    player.get("statistics", []),
                    indent=2,
                    ensure_ascii=False,
                ))

    print("\\n=== FIN DU TEST ===")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
