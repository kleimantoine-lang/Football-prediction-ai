
import streamlit as st

# Configuration du site
st.set_page_config(
    page_title="Football Prediction AI",
    page_icon="⚽",
    layout="wide"
)

# En-tête
st.title("⚽ Football Prediction AI")
st.subheader("Plateforme d'analyse et de prédiction football")

st.markdown("---")

# Indicateurs principaux
col1, col2, col3 = st.columns(3)

with col1:
    st.metric("Matchs analysés", "0")

with col2:
    st.metric("Prédictions disponibles", "0")

with col3:
    st.metric("Confiance moyenne", "En attente")

st.markdown("---")

# Présentation
st.header("📊 Tableau de bord")

st.info(
    "Notre moteur d'analyse est en cours de construction. "
    "Les statistiques et prédictions apparaîtront ici."
)

st.header("🎯 Marchés analysés")

col1, col2, col3 = st.columns(3)

with col1:
    st.subheader("⚽ Over / Under")
    st.write("Analyse du nombre de buts.")

with col2:
    st.subheader("🥅 BTTS")
    st.write("Les deux équipes marquent.")

with col3:
    st.subheader("📈 Buts")
    st.write("Estimation des buts par équipe.")

st.markdown("---")
st.caption("Football Prediction AI — Projet personnel")
