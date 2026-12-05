
import sqlite3
import sys
import math
from pathlib import Path
from datetime import date, timedelta

import streamlit as st
import pandas as pd


# ==================================================
# 1. CONFIGURATION DU PROJET
# ==================================================

ROOT_DIR = Path(__file__).resolve().parent.parent

sys.path.insert(0, str(ROOT_DIR))

DB_PATH = ROOT_DIR / "data" / "database" / "football.db"
CALIBRATOR_DIR = ROOT_DIR / "models" / "calibrators"

from src.statistics import prediction_engine as engine
from src.statistics.calibrated_prediction import (
    predict_calibrated_match
)
from src.statistics.calibration import CalibrationRegistry
from src.ui.upcoming_matches import render_upcoming_matches


st.set_page_config(
    page_title="Football Prediction AI",
    page_icon="⚽",
    layout="wide",
    initial_sidebar_state="expanded"
)

engine.RECENT_MATCHES = 20
engine.VENUE_WEIGHT = 0.60
engine.GENERAL_WEIGHT = 0.40


# ==================================================
# 2. DESIGN DARK PREMIUM BLUE
# ==================================================

st.markdown("""
<style>

/* Fond général */
.stApp {
    background: #0B1220;
    color: #F1F5F9;
}

/* Largeur */
.block-container {
    max-width: 1500px;
    padding-top: 2rem;
    padding-bottom: 3rem;
}

/* Titres */
h1, h2, h3 {
    color: #F1F5F9 !important;
    font-weight: 700 !important;
}

/* Texte */
p, label, .stMarkdown {
    color: #CBD5E1;
}

/* Cartes statistiques */
[data-testid="stMetric"] {
    background: #111D30;
    border: 1px solid #263D5D;
    padding: 20px;
    border-radius: 14px;
}

[data-testid="stMetricValue"] {
    color: #60A5FA !important;
    font-weight: 700;
}

/* Boutons */
.stButton > button {
    background: #2563EB;
    color: white;
    border: 1px solid #3B82F6;
    border-radius: 10px;
    padding: 0.65rem 1rem;
    font-weight: 700;
    transition: 0.2s;
}

.stButton > button:hover {
    background: #1D4ED8;
    color: white;
    border-color: #60A5FA;
}

/* Sélecteurs */
div[data-baseweb="select"] > div {
    background-color: #111D30;
    border-color: #334155;
    border-radius: 9px;
}

/* Champs de saisie */
div[data-baseweb="input"] > div {
    background-color: #111D30;
    border-color: #334155;
}

/* Alertes */
[data-testid="stAlert"] {
    border-radius: 12px;
}

/* Tableaux */
[data-testid="stDataFrame"] {
    border: 1px solid #263D5D;
    border-radius: 12px;
}

/* Séparateurs */
hr {
    border-color: #263449;
}


/* SIDEBAR PREMIUM - PLUS LARGE */
[data-testid="stSidebar"] {
    background: #0F1A2B;
    border-right: 1px solid #263449;
    min-width: 340px;
    max-width: 340px;
}

/* Espacement intérieur */
[data-testid="stSidebar"] > div:first-child {
    padding: 2rem 1.2rem;
}

/* Titres du menu */
[data-testid="stSidebar"] h2,
[data-testid="stSidebar"] h3 {
    font-size: 24px !important;
}

/* Navigation */
[data-testid="stSidebar"] .stRadio {
    margin-top: 15px;
}

[data-testid="stSidebar"] .stRadio label {
    background: #16243A;
    border: 1px solid #263D5D;
    border-radius: 10px;
    padding: 13px 12px;
    margin-bottom: 10px;
    width: 100%;
    transition: 0.2s;
}

[data-testid="stSidebar"] .stRadio label:hover {
    background: #1D3557;
    border-color: #3B82F6;
}

/* Texte de navigation */
[data-testid="stSidebar"] .stRadio p {
    font-size: 16px !important;
    font-weight: 600;
    color: #E2E8F0 !important;
}

/* Logo et textes */
[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] {
    color: #CBD5E1;
}


/* Pied de page */
footer {
    visibility: hidden;
}

/* Bouton Deploy */
[data-testid="stDeployButton"] {
    display: none;
}

</style>
""", unsafe_allow_html=True)


# ==================================================
# 3. FONCTIONS BASE DE DONNÉES
# ==================================================

@st.cache_data
def get_database_information():

    if not DB_PATH.exists():
        return None

    connection = sqlite3.connect(DB_PATH)

    try:
        cursor = connection.cursor()

        cursor.execute("SELECT COUNT(*) FROM matches")
        match_count = cursor.fetchone()[0]

        cursor.execute("SELECT COUNT(*) FROM teams")
        team_count = cursor.fetchone()[0]

        cursor.execute("""
            SELECT MAX(match_date)
            FROM matches
            WHERE home_goals IS NOT NULL
              AND away_goals IS NOT NULL
        """)

        latest_date = cursor.fetchone()[0]

        cursor.execute("""
            SELECT DISTINCT competition
            FROM matches
            ORDER BY competition
        """)

        competitions = [
            row[0] for row in cursor.fetchall()
        ]

        return {
            "match_count": match_count,
            "team_count": team_count,
            "latest_date": latest_date,
            "competitions": competitions
        }

    finally:
        connection.close()


@st.cache_data
def get_teams(competition):

    connection = sqlite3.connect(DB_PATH)

    try:
        cursor = connection.cursor()

        cursor.execute("""
            SELECT DISTINCT t.id, t.name
            FROM teams t
            JOIN (
                SELECT home_team_id AS team_id
                FROM matches
                WHERE competition = ?

                UNION

                SELECT away_team_id AS team_id
                FROM matches
                WHERE competition = ?
            ) m ON m.team_id = t.id
            ORDER BY t.name
        """, (competition, competition))

        return cursor.fetchall()

    finally:
        connection.close()


@st.cache_resource
def load_calibrators():

    registry = CalibrationRegistry()
    registry.load_all(CALIBRATOR_DIR)

    return registry


# ==================================================
# 4. EN-TÊTE
# ==================================================

with st.sidebar:

    st.markdown("## ⚽ FOOTBALL AI")

    st.caption("ANALYTICS PLATFORM")

    st.markdown("---")

    st.markdown("### Navigation")

    page = st.radio(
        "Menu",
        [
            "Dashboard",
            "Matchs à venir",
            "Analyse de match",
            "Performances du modèle"
        ],
        label_visibility="collapsed"
    )

    st.markdown("---")

    st.caption("VERSION 1.0")
    st.caption("Modèle statistique expérimental")


st.markdown(
    "<p style='color:#60A5FA; letter-spacing:3px;"
    "font-size:12px;font-weight:700;'>"
    "FOOTBALL ANALYTICS PLATFORM</p>",
    unsafe_allow_html=True
)

st.title("⚽ Football Prediction AI")

st.caption(
    "Analyse statistique • Machine Learning • Probabilités"
)

st.markdown("---")


# ==================================================
# 5. CHARGEMENT DES DONNÉES
# ==================================================

if not DB_PATH.exists():

    st.error(
        "Base de données introuvable : "
        "data/database/football.db"
    )

    st.stop()


database = get_database_information()

if not database or not database["competitions"]:

    st.error("Impossible de charger les données.")
    st.stop()


if not database["latest_date"]:

    st.error("Aucun match avec résultat disponible.")
    st.stop()


try:

    registry = load_calibrators()

    calibrator_count = len(registry.calibrators)

except Exception as error:

    registry = None
    calibrator_count = 0

    st.error(f"Erreur de chargement des calibrateurs : {error}")


# ==================================================
# 6. DASHBOARD
# ==================================================

if page == "Dashboard":

    st.header("📊 Dashboard")

    st.write(
        "Vue générale de notre base de données "
        "et de notre système de prédiction."
    )

    col1, col2, col3, col4 = st.columns(4)

    with col1:
        st.metric(
            "Matchs enregistrés",
            f"{database['match_count']:,}".replace(",", " ")
        )

    with col2:
        st.metric(
            "Équipes",
            database["team_count"]
        )

    with col3:
        st.metric(
            "Championnats",
            len(database["competitions"])
        )

    with col4:
        st.metric(
            "Calibrateurs",
            calibrator_count
        )

    st.markdown("---")

    st.subheader("🏆 Compétitions disponibles")

    for competition in database["competitions"]:

        st.markdown(
            f"""
            <div style="
                background:#111D30;
                border:1px solid #263D5D;
                border-radius:10px;
                padding:15px;
                margin-bottom:10px;
            ">
                <span style="
                    color:#60A5FA;
                    font-weight:700;
                ">
                    {competition}
                </span>
            </div>
            """,
            unsafe_allow_html=True
        )

    st.markdown("---")

    st.info(
        f"Dernières données disponibles : "
        f"{database['latest_date']}. "
        "La base ne contient pas encore la saison 2026-2027."
    )

    st.subheader("🧠 État du système")

    if registry is not None:

        st.success(
            f"{calibrator_count} calibrateurs chargés correctement."
        )

    else:

        st.warning(
            "Les calibrateurs ne sont pas disponibles."
        )


# ==================================================
# 7. MATCHS À VENIR
# ==================================================

elif page == "Matchs à venir":

    render_upcoming_matches(DB_PATH, registry)


# ==================================================
# 8. ANALYSE DE MATCH
# ==================================================

elif page == "Analyse de match":

    st.header("🎯 Analyse d'un match")

    st.write(
        "Sélectionne un championnat et deux équipes "
        "pour lancer une analyse statistique."
    )

    st.markdown("---")

    competition = st.selectbox(
        "🏆 Championnat",
        database["competitions"]
    )

    teams = get_teams(competition)

    if len(teams) < 2:

        st.warning("Pas assez d'équipes disponibles.")

        st.stop()

    team_options = {
        name: team_id
        for team_id, name in teams
    }

    team_names = list(team_options.keys())

    col1, col2 = st.columns(2)

    with col1:

        home_team = st.selectbox(
            "🏠 Équipe à domicile",
            team_names,
            key="home_team"
        )

    away_options = [
        name for name in team_names
        if name != home_team
    ]

    with col2:

        away_team = st.selectbox(
            "✈️ Équipe à l'extérieur",
            away_options,
            key="away_team"
        )

    latest_date = date.fromisoformat(
        database["latest_date"]
    )

    analysis_date = st.date_input(
        "📅 Date de référence des statistiques",
        value=latest_date + timedelta(days=1),
        min_value=date(2015, 1, 1)
    )

    st.caption(
        "Seuls les matchs antérieurs à cette date "
        "sont utilisés. Le calendrier réel des rencontres "
        "n'est pas vérifié."
    )

    st.markdown("---")

    launch = st.button(
        "⚽ LANCER L'ANALYSE",
        type="primary",
        use_container_width=True
    )

    if launch:

        if registry is None:

            st.error(
                "Impossible de lancer l'analyse : "
                "les calibrateurs ne sont pas chargés."
            )

        else:

            connection = sqlite3.connect(DB_PATH)

            try:

                with st.spinner(
                    "Analyse des statistiques et calcul des probabilités..."
                ):

                    result = predict_calibrated_match(
                        cursor=connection.cursor(),
                        home_team_id=team_options[home_team],
                        away_team_id=team_options[away_team],
                        competition=competition,
                        as_of_date=analysis_date.isoformat(),
                        registry=registry
                    )

                st.session_state["last_prediction"] = {
                    "result": result,
                    "home_team": home_team,
                    "away_team": away_team
                }

            except Exception as error:

                st.error(f"Erreur pendant l'analyse : {error}")

            finally:

                connection.close()


    # --------------------------------------------------
    # AFFICHAGE DES RÉSULTATS
    # --------------------------------------------------

    if "last_prediction" in st.session_state:

        saved = st.session_state["last_prediction"]

        result = saved["result"]

        st.markdown("---")

        st.header("📈 Résultats de l'analyse")

        st.subheader(
            f"{saved['home_team']}  VS  {saved['away_team']}"
        )

        st.caption(
            f"{result['competition']} · "
            f"Données arrêtées au {result['as_of_date']}"
        )

        st.markdown("### ⚽ Buts attendus")

        col1, col2, col3 = st.columns(3)

        with col1:

            st.metric(
                saved["home_team"],
                f"{result['lambda_home']:.2f}"
            )

        with col2:

            st.metric(
                saved["away_team"],
                f"{result['lambda_away']:.2f}"
            )

        with col3:

            st.metric(
                "Total attendu",
                f"{result['total_expected_goals']:.2f}"
            )

        st.markdown("---")

        st.subheader("🎯 Probabilités des marchés")

        market_names = {
            "over_1.5": "Over 1.5 buts",
            "over_2.5": "Over 2.5 buts",
            "over_3.5": "Over 3.5 buts",
            "btts": "BTTS - Les deux équipes marquent"
        }

        rows = []

        for market, name in market_names.items():

            raw = result["raw_probabilities"][market]

            calibrated = (
                result["calibrated_probabilities"][market]
            )

            rows.append({
                "Marché": name,
                "Probabilité brute": raw,
                "Probabilité calibrée": calibrated
            })

        dataframe = pd.DataFrame(rows)

        display_dataframe = dataframe.copy()

        display_dataframe["Probabilité brute"] = (
            display_dataframe["Probabilité brute"]
            .map(lambda value: f"{value:.2%}")
        )

        display_dataframe["Probabilité calibrée"] = (
            display_dataframe["Probabilité calibrée"]
            .map(lambda value: f"{value:.2%}")
        )

        st.dataframe(
            display_dataframe,
            use_container_width=True,
            hide_index=True
        )

        st.markdown("---")

        st.subheader("📊 Comparaison visuelle")

        chart_data = dataframe.set_index("Marché")

        st.bar_chart(
            chart_data,
            color=["#64748B", "#3B82F6"],
            y_label="Probabilité",
            use_container_width=True
        )

        st.info(
            "Les probabilités sont des estimations statistiques. "
            "Elles ne garantissent pas la réussite d'un pari. "
            "Les performances peuvent varier selon les championnats "
            "et les marchés."
        )


# ==================================================
# 8. PERFORMANCES DU MODÈLE
# ==================================================

elif page == "Performances du modèle":

    st.header("📈 Performances du modèle")

    st.write(
        "Cette section présentera les résultats "
        "des validations historiques."
    )

    st.markdown("---")

    st.subheader("Configuration actuelle")

    col1, col2, col3 = st.columns(3)

    with col1:
        st.metric("Historique utilisé", "20 matchs")

    with col2:
        st.metric("Poids domicile / extérieur", "60 %")

    with col3:
        st.metric("Poids forme générale", "40 %")

    st.markdown("---")

    st.subheader("Calibrateurs disponibles")

    if registry is not None:

        st.success(
            f"{calibrator_count} calibrateurs chargés."
        )

        calibration_data = []

        for competition, market in sorted(registry.calibrators):

            calibrator = registry.calibrators[
                (competition, market)
            ]

            calibration_data.append({
                "Compétition": competition,
                "Marché": market,
                "Données d'entraînement": calibrator.training_samples
            })

        st.dataframe(
            pd.DataFrame(calibration_data),
            use_container_width=True,
            hide_index=True
        )

    else:

        st.warning("Aucun calibrateur disponible.")

    st.markdown("---")

    st.info(
        "Les résultats détaillés du backtesting et les comparaisons "
        "avec la baseline seront ajoutés dans cette section. "
        "Une validation historique ne garantit pas les performances futures."
    )


# ==================================================
# 9. PIED DE PAGE
# ==================================================

st.markdown("---")

st.caption(
    "FOOTBALL PREDICTION AI | "
    "Projet personnel | Modèle statistique expérimental"
)
