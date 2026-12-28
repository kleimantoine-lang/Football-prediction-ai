import sys
from pathlib import Path
import json

import streamlit as st

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

CALIBRATOR_DIR = ROOT_DIR / "models" / "calibrators"

from src.database.postgres import get_database_target, postgres_connection
from src.statistics import prediction_engine as engine
from src.statistics.calibration import CalibrationRegistry
from src.ui.upcoming_matches import render_upcoming_matches
from src.ui.performance_dashboard import render_prediction_performance


st.set_page_config(
    page_title="GoalScope — Football AI",
    page_icon="⚽",
    layout="wide",
    initial_sidebar_state="collapsed",
)

engine.RECENT_MATCHES = 20
engine.VENUE_WEIGHT = 0.60
engine.GENERAL_WEIGHT = 0.40

st.markdown("""
<style>
:root {
    --bg: #080D18;
    --surface: #101827;
    --surface-2: #151F30;
    --line: #253247;
    --text: #F4F7FB;
    --muted: #91A0B5;
    --accent: #35D6C3;
    --accent-dark: #0B3434;
}
.stApp {
    background:
      radial-gradient(ellipse at 12% 0%, rgba(37, 68, 87, .34), transparent 34%),
      var(--bg);
    color: var(--text);
}
.block-container { max-width: 1380px; padding-top: 2rem; padding-bottom: 4rem; }
h1, h2, h3, h4 { color: var(--text) !important; letter-spacing: -.035em; }
p, label, .stMarkdown { color: #C4CDDA; }
[data-testid="stSidebar"] { background: #0B1220; border-right: 1px solid var(--line); }
[data-testid="stMetric"] {
    background: linear-gradient(145deg, #151F30, #101827);
    border: 1px solid var(--line);
    padding: 18px 20px;
    border-radius: 16px;
}
[data-testid="stMetricLabel"] { color: var(--muted) !important; }
[data-testid="stMetricValue"] { color: var(--accent) !important; font-weight: 750; }
.stButton > button,
.stButton > button[kind="primary"],
.stButton > button[kind="secondary"] {
    border: 1px solid #35D6C3 !important;
    border-radius: 11px !important;
    min-height: 2.85rem;
    color: #062522 !important;
    -webkit-text-fill-color: #062522 !important;
    background: #35D6C3 !important;
    font-weight: 800 !important;
    opacity: 1 !important;
    box-shadow: 0 5px 18px rgba(53,214,195,.16);
    transition: all .15s ease;
}
.stButton > button p,
.stButton > button span,
.stButton > button div {
    color: #062522 !important;
    -webkit-text-fill-color: #062522 !important;
    opacity: 1 !important;
}
.stButton > button:hover {
    background: #65E8D8 !important;
    border-color: #65E8D8 !important;
    color: #062522 !important;
    transform: translateY(-1px);
}
.stButton > button:disabled {
    background: #293444 !important;
    color: #AAB7C8 !important;
    -webkit-text-fill-color: #AAB7C8 !important;
    border-color: #3B4A60 !important;
    box-shadow: none;
}
.stButton > button:disabled p,
.stButton > button:disabled span { color: #AAB7C8 !important; -webkit-text-fill-color: #AAB7C8 !important; }
div[data-baseweb="select"] > div, div[data-baseweb="input"] > div {
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: 10px;
}
[data-testid="stExpander"] {
    background: rgba(16, 24, 39, .75);
    border: 1px solid var(--line);
    border-radius: 14px;
}
[data-testid="stDataFrame"] { border: 1px solid var(--line); border-radius: 12px; }
hr { border-color: var(--line); }
footer, [data-testid="stDeployButton"] { visibility: hidden; }
.eyebrow {
    color: var(--accent);
    font-size: .72rem;
    font-weight: 800;
    letter-spacing: .19em;
    text-transform: uppercase;
}
.hero {
    background: linear-gradient(120deg, rgba(30, 48, 65, .95), rgba(16, 24, 39, .96));
    border: 1px solid #2B3C50;
    border-radius: 22px;
    padding: 2rem 2.1rem;
}
.hero p { color: #AAB7C8; max-width: 680px; }
.brand-mark {
    display: inline-flex; align-items: center; justify-content: center;
    width: 42px; height: 42px; border-radius: 13px;
    background: var(--accent); color: #062522; font-size: 1.35rem;
    margin-right: 12px;
}
.muted { color: var(--muted); font-size: .9rem; }
.pill {
    display: inline-block; padding: 5px 10px; border-radius: 999px;
    background: rgba(53,214,195,.12); border: 1px solid rgba(53,214,195,.30);
    color: var(--accent); font-size: .75rem; font-weight: 700;
}
.market-card {
    background: linear-gradient(155deg, #172235, #101827);
    border: 1px solid #2A3A50; border-radius: 16px; padding: 16px;
}
</style>
""", unsafe_allow_html=True)


@st.cache_data(ttl=300)
def get_database_information():
    with postgres_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM matches")
            match_count = cursor.fetchone()[0]
            cursor.execute("SELECT COUNT(*) FROM teams")
            team_count = cursor.fetchone()[0]
            cursor.execute("""
                SELECT MAX(match_date) FROM matches
                WHERE home_goals IS NOT NULL AND away_goals IS NOT NULL
            """)
            latest = cursor.fetchone()[0]
            cursor.execute("SELECT COUNT(*) FROM matches WHERE match_date >= CURRENT_DATE AND home_goals IS NULL AND away_goals IS NULL")
            upcoming_count = cursor.fetchone()[0]
            cursor.execute("SELECT COUNT(DISTINCT competition) FROM matches")
            competition_count = cursor.fetchone()[0]
    return {
        "match_count": match_count,
        "team_count": team_count,
        "latest_date": latest.isoformat() if latest else None,
        "upcoming_count": upcoming_count,
        "competition_count": competition_count,
    }


@st.cache_resource
def load_calibrators():
    registry = CalibrationRegistry()
    artifact_path = CALIBRATOR_DIR / "registry.joblib"
    manifest_path = CALIBRATOR_DIR / "provenance.json"
    if not artifact_path.exists() or not manifest_path.exists():
        return registry
    with manifest_path.open("r", encoding="utf-8") as file:
        manifest = json.load(file)
    training = manifest.get("training", {})
    if training.get("venue_fallback_policy") != engine.VENUE_FALLBACK_POLICY:
        return registry
    registry.load_all(CALIBRATOR_DIR)
    return registry


def render_home(database):
    st.markdown('<div class="eyebrow">FOOTBALL ANALYTICS · GOAL MARKETS</div>', unsafe_allow_html=True)
    st.markdown("""
    <div class="hero">
      <div class="pill">FOOTBALL PREDICTION AI</div>
      <h1 style="margin:.9rem 0 .45rem;font-size:2.55rem">Les matchs, sous un autre angle.</h1>
      <p>Des estimations de buts construites à partir des résultats historiques. Choisis une rencontre, lance l'analyse et compare les quatre marchés essentiels.</p>
    </div>
    """, unsafe_allow_html=True)
    st.write("")
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Matchs en base", f"{database['match_count']:,}".replace(",", " "))
    c2.metric("Équipes", f"{database['team_count']:,}".replace(",", " "))
    c3.metric("Championnats", database["competition_count"])
    c4.metric("Matchs à venir", database["upcoming_count"])
    st.write("")
    st.markdown("### Commencer")
    left, right = st.columns([1.3, 1])
    with left:
        st.markdown("""
        <div class="market-card">
          <div class="eyebrow">ANALYSE PRINCIPALE</div>
          <h3 style="margin:.5rem 0">Trouve ton prochain match</h3>
          <p class="muted">Sélectionne un championnat et une rencontre. Le moteur estime les buts attendus et les probabilités des marchés.</p>
        </div>
        """, unsafe_allow_html=True)
        st.button(
            "Ouvrir les matchs à analyser  →",
            type="primary",
            use_container_width=True,
            on_click=lambda: st.session_state.update(current_page="Matchs"),
        )
    with right:
        st.markdown("""
        <div class="market-card">
          <div class="eyebrow">4 MARCHÉS · RIEN DE PLUS</div>
          <h3 style="margin:.5rem 0">Une lecture claire</h3>
          <p class="muted">Over 1.5 · Over 2.5 · Over 3.5 · BTTS. Pas de marchés joueurs, cartons ou tirs.</p>
        </div>
        """, unsafe_allow_html=True)
    st.write("")
    st.caption(
        f"Dernier score historique enregistré : {database['latest_date'] or 'indisponible'}. "
        "Les probabilités sont des estimations statistiques, jamais des garanties."
    )


with st.sidebar:
    st.markdown("## ⚽ GoalScope")
    st.caption("FOOTBALL PREDICTION AI")
    st.markdown("---")
    page = st.radio(
        "Navigation",
        ["Accueil", "Matchs", "Performances"],
        key="current_page",
        label_visibility="collapsed",
    )
    st.markdown("---")
    st.caption("VERSION EXPÉRIMENTALE")


try:
    database_target = get_database_target()
    database = get_database_information()
except Exception as error:
    st.error(f"Connexion à PostgreSQL impossible : {error}")
    st.stop()

try:
    registry = load_calibrators()
except Exception as error:
    registry = CalibrationRegistry()
    st.warning(f"Calibration indisponible : les probabilités brutes seront affichées. Détail : {error}")

if page == "Accueil":
    render_home(database)
elif page == "Matchs":
    render_upcoming_matches(registry)
else:
    render_prediction_performance()

st.markdown("---")
st.caption("GOALSCOPE · Analyse statistique expérimentale · Aucun résultat ni gain garanti")
