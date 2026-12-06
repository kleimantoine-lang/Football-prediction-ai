
import tomllib
import urllib.request
import urllib.parse
import json
from pathlib import Path

with open(".streamlit/secrets.toml", "rb") as file:
    secrets = tomllib.load(file)

api_key = secrets["api"]["API_FOOTBALL_KEY"]

fixture_id = 1208021

url = (
    "https://v3.football.api-sports.io/fixtures/players?"
    + urllib.parse.urlencode({"fixture": fixture_id})
)

request = urllib.request.Request(
    url,
    headers={"x-apisports-key": api_key}
)

with urllib.request.urlopen(request, timeout=30) as response:
    data = json.loads(response.read().decode("utf-8"))

print("\n=== STRUCTURE BRUTE DES STATISTIQUES ===")

for equipe in data.get("response", []):
    for joueur in equipe.get("players", []):
        profil = joueur.get("player", {})

        if profil.get("name") in [
            "Casemiro",
            "André Onana",
            "Amad Diallo"
        ]:
            print("\nJOUEUR :", profil.get("name"))
            print(json.dumps(
                joueur.get("statistics", []),
                indent=2,
                ensure_ascii=False
            ))

print("\n=== FIN DU TEST ===")
