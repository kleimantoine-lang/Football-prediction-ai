import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import json
from collections import defaultdict

from src.database.postgres import postgres_connection

DATA = ROOT / "data" / "player_data_audit" / "player_match_stats.jsonl"

api_teams = defaultdict(set)

with DATA.open(encoding="utf-8") as f:
    for line in f:
        row = json.loads(line)
        api_teams[row["league"]].add(row["home"])
        api_teams[row["league"]].add(row["away"])

with postgres_connection() as conn:
    with conn.cursor() as cur:
        cur.execute("""
            SELECT DISTINCT competition
            FROM matches
            ORDER BY competition
        """)
        competitions = [r[0] for r in cur.fetchall()]

        cur.execute("""
            SELECT DISTINCT t.name, m.competition
            FROM teams t
            JOIN matches m
              ON t.id = m.home_team_id
              OR t.id = m.away_team_id
            ORDER BY m.competition, t.name
        """)
        db_teams = cur.fetchall()

print("\n========== COMPÉTITIONS POSTGRESQL ==========")
for competition in competitions:
    print(competition)

print("\n========== ÉQUIPES API PAR COMPÉTITION ==========")
for league, teams in sorted(api_teams.items()):
    print(f"\n--- {league} ({len(teams)}) ---")
    for team in sorted(teams):
        print(team)

print("\n========== ÉQUIPES POSTGRESQL ==========")
for name, competition in db_teams:
    print(f"{competition} | {name}")
