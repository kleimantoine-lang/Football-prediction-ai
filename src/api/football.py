"""Small API-Football HTTP client with mandatory shared quota reservation."""
from __future__ import annotations

import json
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from src.api.quota import reserve_api_call

BASE_URL = "https://v3.football.api-sports.io"


def api_get(
    path: str,
    params: dict[str, Any],
    api_key: str,
    *,
    user_agent: str = "FootballPredictionAI/1.0",
    timeout: int = 40,
) -> dict[str, Any]:
    """Perform one GET request after reserving it in the shared daily ledger."""
    clean_path = str(path).strip().lstrip("/")
    if not clean_path:
        raise ValueError("Le chemin API-Football ne peut pas être vide.")
    if not api_key:
        raise ValueError("La clé API-Football est absente.")

    reserve_api_call(clean_path)
    query = urlencode(params)
    url = f"{BASE_URL}/{clean_path}"
    if query:
        url = f"{url}?{query}"

    request = Request(
        url,
        headers={
            "x-apisports-key": str(api_key),
            "User-Agent": user_agent,
        },
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        body = error.read().decode("utf-8", errors="replace")
        if error.code == 429:
            raise RuntimeError(
                "API-Football a renvoyé HTTP 429. La requête reste comptée "
                "dans le budget journalier."
            ) from error
        raise RuntimeError(
            f"Erreur API-Football HTTP {error.code}: {body[:500]}"
        ) from error
    except (URLError, TimeoutError) as error:
        raise RuntimeError(
            f"Erreur réseau API-Football : {error}. La requête reste comptée."
        ) from error
    except json.JSONDecodeError as error:
        raise RuntimeError(
            "API-Football a renvoyé une réponse JSON invalide. "
            "La requête reste comptée."
        ) from error

    if payload.get("errors"):
        raise RuntimeError(f"Erreur renvoyée par API-Football : {payload['errors']}")
    return payload
