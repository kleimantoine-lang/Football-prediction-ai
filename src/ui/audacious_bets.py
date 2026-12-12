"""Read-only Paris Audacieux board; never manufactures picks or odds."""
import json

import pandas as pd
import streamlit as st

from src.database.postgres import postgres_connection


def _as_object(value):
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value or "{}")
            return parsed if isinstance(parsed, dict) else {}
        except (TypeError, json.JSONDecodeError):
            return {}
    return {}


def extract_recorded_prices(rows):
    """Expand only bookmaker prices actually present in saved snapshots."""
    candidates = []
    for row in rows:
        prediction_id, match_date, competition, home, away, probabilities, odds = row
        probabilities = _as_object(probabilities)
        odds = _as_object(odds)
        for bookmaker, markets in odds.items():
            if not isinstance(markets, dict):
                continue
            for market, price in markets.items():
                try:
                    price = float(price)
                except (TypeError, ValueError):
                    continue
                if price <= 1:
                    continue
                candidates.append({
                    "Cote": price,
                    "Bookmaker": str(bookmaker),
                    "Marché": str(market),
                    "Rencontre": f"{home} — {away}",
                    "Championnat": competition,
                    "Date": match_date,
                    "Probabilité enregistrée": probabilities.get(market),
                    "ID analyse": prediction_id,
                })
    return sorted(candidates, key=lambda item: item["Cote"], reverse=True)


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

    frame = pd.DataFrame(candidates)
    st.dataframe(frame, use_container_width=True, hide_index=True)
    st.caption(
        "Tri décroissant par cote. La présence d'une cote élevée ne signifie pas qu'un pari "
        "présente une value. Le nombre affiché peut être inférieur à l'objectif de 20."
    )
