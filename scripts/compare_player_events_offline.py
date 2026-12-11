import sys
import json
from pathlib import Path
from collections import Counter

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from audit_player_events import (
    load_player_rows,
    select_fixture_sample,
    EVENTS_FILE,
    compare_rows,
    write_csv,
    PLAYER_REPORT,
    FIXTURE_REPORT,
    SUMMARY_FILE,
    OUTPUT_DIR,
)

rows = load_player_rows()
selected = set(select_fixture_sample(rows, 50))

records = {}

with EVENTS_FILE.open("r", encoding="utf-8") as f:
    for line in f:
        try:
            item = json.loads(line)
            fid = int(item["fixture_id"])
            if fid in selected:
                records[fid] = item
        except (ValueError, KeyError, json.JSONDecodeError):
            continue

players, fixtures = compare_rows(rows, records)

write_csv(PLAYER_REPORT, players)
write_csv(FIXTURE_REPORT, fixtures)

summary = {
    "mode": "offline",
    "selected_fixtures": len(selected),
    "fixtures_with_events": len(set(records) & selected),
    "pending_fixtures": len(selected - set(records)),
    "api_calls_this_run": 0,
    "players_compared": len(players),
    "goals_check_counts": dict(Counter(
        r["goals_check"] for r in players
    )),
    "assists_check_counts": dict(Counter(
        r["assists_check"] for r in players
    )),
}

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
SUMMARY_FILE.write_text(
    json.dumps(summary, ensure_ascii=False, indent=2),
    encoding="utf-8",
)

print("\n=== COMPARAISON HORS LIGNE ===")
print(json.dumps(summary, ensure_ascii=False, indent=2))
print("\nRapport joueurs :", PLAYER_REPORT)
print("Rapport matchs :", FIXTURE_REPORT)