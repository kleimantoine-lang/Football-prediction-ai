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
from src.ui.player_predictions import render_player_predictions
from src.ui.audacious_bets import render_audacious_bets

st.set_page_config(
    page_title="Football Prediction AI",
    page_icon="⚽",
    layout="wide",
    initial_sidebar_state="expanded",
)

engine.RECENT_MATCHES = 20
engine.VENUE_WEIGHT = 0.60
engine.GENERAL_WEIGHT = 0.40

# Dark premium interface: visual hierarchy first, technical detail on demand.
st.markdown("""
<style>
:root {
    --bg: #080F1D;
    --panel: #111C2E;
    --panel-2: #16243A;
    --border: #263B58;
    --blue: #60A5FA;
    --text: #F1F5F9;
    --muted: #9FB0C7;
}
.stApp { background: radial-gradient(ellipse at 15% 0%, #142744 0%, var(--bg) 48%); color: var(--text); }
.block-container { max-width: 1480px; padding-top: 1.8rem; padding-bottom: 3rem; }
h1,h2,h3,h4 { color: var(--text) !important; letter-spacing: -0.02em; }
p, label, .stMarkdown { color: #CBD5E1; }
[data-testid="stMetric"] {
    background: linear-gradient(145deg, #15243A, #101A2B);
    border: 1px solid var(--border); padding: 18px; border-radius: 16px;
}
[data-testid="stMetricValue"] { color: var(--blue) !important; font-weight: 750; }
.stButton > button {
    border-radius: 12px; min-height: 2.8rem; font-weight: 700;
    border: 1px solid #3B82F6; background: linear-gradient(120deg,#2563EB,#1D4ED8);
}
.stButton > button:hover { border-color: #93C5FD; background: #1E40AF; }
div[data-baseweb="select"] > div, div[data-baseweb="input"] > div {
    background: var(--panel); border-color: var(--border); border-radius: 10px;
}
[data-testid="stSidebar"] { background: #0B1525; border-right: 1px solid var(--border); min-width: 300px; max-width: 300px; }
[data-testid="stSidebar"] > div:first-child { padding: 1.8rem 1.1rem; }
[data-testid="stSidebar"] .stRadio label {
    background: #132139; border: 1px solid #263B58; border-radius: 12px;
    padding: 12px; margin-bottom: 8px; width: 100%;
}
[data-testid="stSidebar"] .stRadio label:hover { background: #1B3151; border-color: #3B82F6; }
[data-testid="stSidebar"] .stRadio p { font-size: 15px !important; font-weight: 650; color: #E2E8F0 !important; }
[data-testid="stExpander"] { background: rgba(17,28,46,.7); border: 1px solid var(--border); border-radius: 12px; }
[data-testid="stDataFrame"] { border: 1px solid var(--border); border-radius: 12px; }
hr { border-color: var(--border); }
footer, [data-testid="stDeployButton"] { visibility: hidden; }
.eyebrow { color: #60A5FA; letter-spacing: .18em; font-size: .72rem; font-weight: 800; }
.hero {
    background: linear-gradient(115deg, rgba(30,64,115,.55), rgba(17,28,46,.92));
    border: 1px solid #2B4B73; border-radius: 20px; padding: 1.4rem 1.6rem;
}
.small-muted { color: #9FB0C7; font-size: .88rem; }
</style>
""", unsafe_allow_html=True)


@st.cache_data
def get_database_information(database_target):
    with postgres_connection() as connection:
        cursor = connection.cursor()
        cursor.execute("SELECT COUNT(*) FROM matches")
        match_count = cursor.fetchone()[0]
        cursor.execute("SELECT COUNT(*) FROM teams")
        team_count = cursor.fetchone()[0]
        cursor.execute("""
            SELECT MAX(match_date) FROM matches
            WHERE home_goals IS NOT NULL AND away_goals IS NOT NULL
        """)
        latest = cursor.fetchone()[0]
        cursor.execute("SELECT DISTINCT competition FROM matches ORDER BY competition")
        competitions = [row[0] for row in cursor.fetchall()]
        return {
            "match_count": match_count,
            "team_count": team_count,
            "latest_date": latest.isoformat() if latest else None,
            "competitions": competitions,
        }


@st.cache_data
def get_teams(competition):
    with postgres_connection() as connection:
        cursor = connection.cursor()
        cursor.execute("""
            SELECT DISTINCT t.id, t.name
            FROM teams t
            JOIN (
                SELECT home_team_id AS team_id FROM matches WHERE competition = %s
                UNION
                SELECT away_team_id AS team_id FROM matches WHERE competition = %s
            ) m ON m.team_id = t.id
            ORDER BY t.name
        """, (competition, competition))
        return cursor.fetchall()


@st.cache_resource
def load_calibrators():
    """Load only calibrators trained with the current prediction-engine policy."""
    registry = CalibrationRegistry()
    artifact_path = CALIBRATOR_DIR / "registry.joblib"
    manifest_path = CALIBRATOR_DIR / "provenance.json"

    if not artifact_path.exists() or not manifest_path.exists():
        st.warning(
            "Calibrateurs désactivés : leur provenance ou leur compatibilité "
            "avec le moteur actuel n'est pas vérifiable. Réentraîne un registre "
            "candidat et valide-le avant activation."
        )
        return registry

    with manifest_path.open("r", encoding="utf-8") as manifest_file:
        manifest = json.load(manifest_file)

    training = manifest.get("training", {})
    if training.get("venue_fallback_policy") != engine.VENUE_FALLBACK_POLICY:
        st.warning(
            "Calibrateurs désactivés : ils n'ont pas été entraînés avec la "
            "politique actuelle de pondération domicile/extérieur."
        )
        return registry

    registry.load_all(CALIBRATOR_DIR)
    return registry


with st.sidebar:
    st.markdown("## ⚽ FOOTBALL AI")
    st.caption("PREDICTION & MATCH INSIGHTS")
    st.markdown("---")
    st.markdown("### Navigation")
    page = st.radio(
        "Menu",
        ["Accueil", "Analyse de match", "Pronostics joueurs", "Paris Audacieux", "Performances"],
        label_visibility="collapsed",
    )
    st.markdown("---")
    st.caption("VERSION 1.1 · DARK EDITION")
    st.caption("Modèle statistique expérimental")

st.markdown('<div class="eyebrow">FOOTBALL ANALYTICS PLATFORM</div>', unsafe_allow_html=True)
st.title("Football Prediction AI")
st.caption("Des statistiques expliquées simplement. Les détails techniques restent accessibles au clic.")

try:
    database_target = get_database_target()
    database = get_database_information(database_target)
except Exception as error:
    st.error(f"Connexion à PostgreSQL local impossible : {error}")
    st.stop()

if not database or not database["competitions"]:
    st.error("Aucune donnée de championnat disponible.")
    st.stop()
if not database["latest_date"]:
    st.error("Aucun match terminé disponible pour alimenter les analyses.")
    st.stop()

try:
    registry = load_calibrators()
    calibrator_count = len(registry.calibrators)
except Exception as error:
    registry = None
    calibrator_count = 0
    st.error(f"Chargement des calibrateurs impossible : {error}")


if page == "Accueil":
    st.markdown("""
    <div class="hero">
      <div class="eyebrow">VOTRE CENTRE DE PILOTAGE</div>
      <h2 style="margin:.35rem 0">Comprendre les matchs, sans être expert.</h2>
      <div class="small-muted">L'IA étudie les résultats passés et estime plusieurs scénarios de buts.</div>
    </div>
    """, unsafe_allow_html=True)
    st.write("")
    c1, c2, c3 = st.columns(3)
    c1.metric("Matchs dans la base", f"{database['match_count']:,}".replace(",", " "))
    c2.metric("Équipes suivies", database["team_count"])
    c3.metric("Championnats", len(database["competitions"]))
    st.markdown("### 🧠 Comment fonctionne le site ?")
    steps = st.columns(3)
    steps[0].markdown("**1 · Choisir un match**\n\nSélectionne une rencontre dans le calendrier ou compare deux équipes.")
    steps[1].markdown("**2 · Lire les estimations**\n\nLes barres montrent les chances estimées pour chaque type de pari.")
    steps[2].markdown("**3 · Vérifier la cote**\n\nSi tu saisis une cote, le site compare son prix à l'estimation de l'IA.")
    st.markdown("---")
    st.markdown("### 🗃️ Données disponibles")
    comp_cols = st.columns(min(3, len(database["competitions"])))
    for index, competition in enumerate(database["competitions"]):
        comp_cols[index % len(comp_cols)].markdown(
            f'<div style="background:#111C2E;border:1px solid #263B58;border-radius:12px;padding:14px;margin-bottom:8px;color:#DBEAFE;font-weight:650">{competition}</div>',
            unsafe_allow_html=True,
        )
    st.caption(f"Dernier résultat historique enregistré : {database['latest_date']}.")
    with st.expander("État technique du moteur"):
        st.write(f"Calibrateurs chargés : {calibrator_count}")
        st.write("Base de données : PostgreSQL local")
        st.write("Source calendrier et scores : synchronisation OpenFootball")
        st.caption("Une bonne couverture historique mesure le volume de données, pas la certitude d'un pronostic.")

elif page == "Analyse de match":
    render_upcoming_matches(registry)

elif page == "Pronostics joueurs":
    render_player_predictions()

elif page == "Paris Audacieux":
    render_audacious_bets(registry)

elif page == "Performances":
    render_prediction_performance()

st.markdown("---")
st.caption("FOOTBALL PREDICTION AI · Outil statistique expérimental · Pas de garantie de gain")
