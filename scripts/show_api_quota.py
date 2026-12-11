#!/usr/bin/env python3
"""Display the API-Football quota ledger for the current UTC day."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.api.quota import ApiQuotaNotInitialized, get_daily_usage


def main() -> int:
    try:
        usage = get_daily_usage()
    except ApiQuotaNotInitialized as error:
        print(f"Compteur non prêt : {error}")
        return 1

    print(f"Date UTC : {usage['usage_date']}")
    if not usage["initialized"]:
        print("Compteur non initialisé.")
        print("Consulte le quota API-Football, puis lance scripts/init_api_quota.py.")
        return 1

    print(f"Requêtes utilisées : {usage['requests_used']}/{usage['daily_limit']}")
    print(f"Requêtes restantes : {usage['remaining']}")
    print(
        f"Fenêtre minute : {usage['minute_requests_used']}/"
        f"{usage['minute_limit']} | Restant : {usage['minute_remaining']}"
    )
    print(f"Base initiale : {usage['baseline_requests']}")
    print(f"Dernier endpoint : {usage['last_endpoint'] or '—'}")
    print(f"Dernière mise à jour : {usage['updated_at'] or '—'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
