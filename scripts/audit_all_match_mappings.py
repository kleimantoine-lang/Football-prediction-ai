import sys
import json
import re
import unicodedata
from pathlib import Path
from datetime import datetime

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.database.postgres import postgres_connection

DATA = ROOT / "data" / "player_data_audit" / "player_match_stats.jsonl"

# Les clés et valeurs sont normalisées par normalize_basic().
ALIAS_GROUPS = [
    # Premier League
    ("wolves", "wolverhampton wanderers", "wolverhampton wanderers fc"),
    ("west ham", "west ham united", "west ham united fc"),
    ("newcastle", "newcastle united", "newcastle united fc"),
    ("leicester", "leicester city", "leicester city fc"),
    ("tottenham", "tottenham hotspur", "tottenham hotspur fc", "spurs"),
    ("ipswich", "ipswich town", "ipswich town fc"),
    ("brighton", "brighton hove albion", "brighton hove albion fc"),
    ("manchester united", "man united", "man utd", "manchester united fc"),
    ("manchester city", "man city", "manchester city fc"),
    ("bournemouth", "afc bournemouth"),

    # Liga
    ("alaves", "deportivo alaves", "cd alaves"),
    ("atletico madrid", "club atletico de madrid", "atletico"),
    ("barcelona", "fc barcelona"),
    ("celta vigo", "rc celta", "rc celta de vigo", "celta de vigo"),
    ("espanyol", "rcd espanyol de barcelona", "espanyol barcelona"),
    ("mallorca", "rcd mallorca"),
    ("las palmas", "ud las palmas"),
    ("leganes", "cd leganes"),
    ("osasuna", "ca osasuna"),
    ("real betis", "real betis balompie"),
    ("real madrid", "real madrid cf"),
    ("real sociedad", "real sociedad de futbol"),
    ("valladolid", "real valladolid", "real valladolid cf"),
    ("rayo vallecano", "rayo vallecano de madrid"),
    ("valencia", "valencia cf"),
    ("sevilla", "sevilla fc"),
    ("villarreal", "villarreal cf"),

    # Serie A
    ("inter", "internazionale", "internazionale milano",
     "fc internazionale milano"),
    ("genoa", "genoa cfc"),
    ("lecce", "us lecce"),
    ("atalanta", "atalanta bc"),
    ("torino", "torino fc"),
    ("cagliari", "cagliari calcio"),
    ("lazio", "ss lazio", "lazio roma"),
    ("hellas verona", "hellas verona fc"),
    ("ac milan", "milan"),
    ("roma", "as roma"),
    ("fiorentina", "acf fiorentina"),
    ("bologna", "bologna fc", "bologna fc 1909"),
    ("como", "como 1907"),
    ("empoli", "empoli fc"),
    ("napoli", "ssc napoli"),
    ("parma", "parma calcio 1913"),
    ("udinese", "udinese calcio"),
    ("monza", "ac monza"),
    ("venezia", "venezia fc"),
    ("juventus", "juventus fc"),

    # Bundesliga
    ("heidenheim", "1 fc heidenheim", "1 fc heidenheim 1846"),
    ("mainz", "fsv mainz 05", "1 fsv mainz 05"),
    ("bayer leverkusen", "bayer 04 leverkusen"),
    ("borussia monchengladbach", "bor monchengladbach"),
    ("st pauli", "fc st pauli", "fc st pauli 1910"),
    ("elversberg", "sv elversberg", "sv 07 elversberg"),
    ("werder bremen", "sv werder bremen"),
    ("bochum", "vfl bochum", "vfl bochum 1848"),
    ("bayern munchen", "fc bayern munchen"),
    ("hoffenheim", "1899 hoffenheim", "tsg 1899 hoffenheim"),
    ("union berlin", "1 fc union berlin"),

    # Ligue 1
    ("angers", "angers sco"),
    ("auxerre", "aj auxerre"),
    ("le havre", "le havre ac"),
    ("lens", "racing club de lens"),
    ("lille", "lille osc"),
    ("lyon", "olympique lyonnais"),
    ("marseille", "olympique de marseille"),
    ("monaco", "as monaco"),
    ("montpellier", "montpellier hsc"),
    ("nice", "ogc nice"),
    ("paris saint germain", "paris saint germain fc",
     "paris sg", "psg"),
    ("reims", "stade de reims"),
    ("rennes", "stade rennais fc 1901", "stade rennais"),
    ("saint etienne", "as saint etienne"),
    ("strasbourg", "rc strasbourg alsace"),
    ("toulouse", "toulouse fc"),
    ("metz", "fc metz"),
    ("nantes", "fc nantes"),
    ("brest", "stade brestois 29"),
    ("paris fc", "paris football club"),
]

def normalize_basic(name):
    name = unicodedata.normalize("NFKD", str(name))
    name = "".join(c for c in name if not unicodedata.combining(c))
    name = name.casefold()
    name = re.sub(r"[^a-z0-9 ]", " ", name)
    name = " ".join(name.split())

    # Retire uniquement les préfixes/suffixes courants.
    tokens = name.split()
    removable = {"fc", "afc", "cf", "sc"}

    while tokens and tokens[0] in removable:
        tokens.pop(0)

    while tokens and tokens[-1] in removable:
        tokens.pop()

    return " ".join(tokens)

ALIASES = {}
for group in ALIAS_GROUPS:
    canonical = normalize_basic(group[0])
    for name in group:
        ALIASES[normalize_basic(name)] = canonical

def normalize(name):
    basic = normalize_basic(name)
    return ALIASES.get(basic, basic)

fixtures = {}

with DATA.open(encoding="utf-8") as f:
    for line in f:
        row = json.loads(line)
        fixtures[int(row["fixture_id"])] = {
            "date": datetime.fromisoformat(row["date"]).date(),
            "competition": row["league"],
            "home": row["home"],
            "away": row["away"],
        }

exact = []
alias_matches = []
ambiguous = []
missing = []

with postgres_connection() as conn:
    with conn.cursor() as cur:
        for fixture_id, api in fixtures.items():
            cur.execute("""
                SELECT m.id, ht.name, at.name
                FROM matches m
                JOIN teams ht ON ht.id = m.home_team_id
                JOIN teams at ON at.id = m.away_team_id
                WHERE m.match_date = %s
                  AND LOWER(TRIM(m.competition)) = LOWER(TRIM(%s))
            """, (api["date"], api["competition"]))

            candidates = cur.fetchall()
            scored = []

            for db_id, db_home, db_away in candidates:
                if (
                    normalize(api["home"]) == normalize(db_home)
                    and normalize(api["away"]) == normalize(db_away)
                ):
                    scored.append((db_id, db_home, db_away))

            if len(scored) == 1:
                result = (
                    fixture_id,
                    scored[0][0],
                    api["home"],
                    api["away"],
                    scored[0][1],
                    scored[0][2],
                )

                if (
                    normalize_basic(api["home"]) == normalize_basic(scored[0][1])
                    and normalize_basic(api["away"]) == normalize_basic(scored[0][2])
                ):
                    exact.append(result)
                else:
                    alias_matches.append(result)

            elif len(scored) > 1:
                ambiguous.append((fixture_id, api, scored))

            else:
                missing.append((fixture_id, api, candidates))

print("\n========== BILAN ==========")
print("Matchs analysés :", len(fixtures))
print("Correspondances exactes :", len(exact))
print("Correspondances avec alias :", len(alias_matches))
print("Correspondances ambiguës :", len(ambiguous))
print("Non retrouvés :", len(missing))
print("Taux de correspondance : {:.1f}%".format(
    100 * (len(exact) + len(alias_matches)) / len(fixtures)
    if fixtures else 0
))

print("\n========== EXEMPLES AVEC ALIAS ==========")
for item in alias_matches[:30]:
    print(
        f"API {item[0]} -> DB {item[1]} | "
        f"{item[2]} - {item[3]} / {item[4]} - {item[5]}"
    )

print("\n========== NON RETROUVÉS ==========")
for fixture_id, api, candidates in missing[:30]:
    print(
        f"API {fixture_id} : {api['home']} - {api['away']} "
        f"| {api['date']} | Candidats : {candidates[:3]}"
    )

print("\n========== AMBIGUS ==========")
for item in ambiguous[:20]:
    print(item)
