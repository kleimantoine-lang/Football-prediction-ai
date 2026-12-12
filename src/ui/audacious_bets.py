"""Read-only Paris Audacieux board; never manufactures picks or odds."""
import pandas as pd
import streamlit as st

from src.database.postgres import postgres_connection
from src.statistics.audacious_bets import extract_recorded_prices


def load_recorded_candidates():
    with postgres_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT EXISTS (
                    SELECT 1 FROM information_schema.tables
                    WHERE table_schema = 'public' AND table_name = 'prediction_history'
                )
                """
            )
            if not cursor.fetchone()[0]:
                return []
            cursor.execute(
                """
                SELECT p.id, m.match_date, p.competition, p.home_team, p.away_team,
                       p.calibrated_probabilities_json, p.bookmaker_odds_json
                FROM public.prediction_history AS p
                JOIN public.matches AS m ON m.id = p.match_id
                WHERE m.match_date >= CURRENT_DATE
                  AND (m.home_goals IS NULL OR m.away_goals IS NULL)
                ORDER BY m.match_date, p.id DESC
                """
            )
            return extract_recorded_prices(cursor.fetchall())


def render_audacious_bets():
    st.header("🔥 Paris Audacieux")
    st.caption(
        "Rubrique gratuite — priorité aux cotes élevées. Le tableau ne reprend que des cotes "
        "réellement enregistrées dans les analyses existantes."
    )
    st.warning(
        "Mode préparation : les probabilités des modèles de match ne sont pas encore validées "
        "pour sélectionner automatiquement des paris audacieux. Aucune value ni EV n'est calculée."
    )
    try:
        candidates = load_recorded_candidates()
    except Exception as error:
        st.error(f"Lecture des analyses et des cotes impossible : {error}")
        return

    st.metric("Cotes enregistrées pour les prochains matchs", len(candidates))
    if not candidates:
        st.info(
            "Aucune cote disponible pour les prochains matchs. Saisis d'abord une cote réelle "
            "dans une analyse de match ; aucune cote bookmaker ne sera inventée ici."
        )
        return

    st.dataframe(pd.DataFrame(candidates), use_container_width=True, hide_index=True)
    st.caption(
        "Tri décroissant par cote. La présence d'une cote élevée ne signifie pas qu'un pari "
        "présente une value. Le nombre affiché peut être inférieur à l'objectif de 20."
    )
