import json
from pathlib import Path
from collections import defaultdict

path = Path("data/player_data_audit/player_match_stats.jsonl")
rows = [json.loads(line) for line in path.open(encoding="utf-8")]

fields = [
    "total_shots", "shots_on_target", "goals",
    "assists", "key_passes", "total_passes", "tackles"
]

groups = defaultdict(list)

for row in rows:
    minutes = row.get("minutes")
    if isinstance(minutes, (int, float)) and minutes >= 60:
        groups[row.get("position", "?")].append(row)

print("JOUEURS AVEC AU MOINS 60 MINUTES")

for position, players in sorted(groups.items()):
    print(f"\nPOSTE : {position} — {len(players)} joueurs")
    for field in fields:
        nulls = sum(p["raw_values"].get(field) is None for p in players)
        percentage = 100 * nulls / len(players)
        print(f"  {field}: {nulls} null ({percentage:.1f} %)")

