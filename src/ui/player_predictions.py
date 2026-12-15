"""Read-only player prediction centre with strict data-quality gates."""
import pandas as pd
import streamlit as st

from src.database.postgres import postgres_connection


MARKETS = {
    "assists": ("Passe décisive", "Prioritaire, mais les NULL doivent être réconciliés."),
    "total_shots": ("Tirs totaux", "En préparation : sémantique des NULL non validée."),
    "shots_on_target": ("Tirs cadrés", "En préparation : sémantique des NULL non validée."),
    "goals": ("Buteur", "En préparation : réconciliation événements / scores requise."),
}


def _table_exists(cursor, table_name):
    cursor.execute(
        """
        SELECT EXISTS (
            SELECT 1 FROM information_schema.tables
            WHERE table_schema = 'public' AND table_name = %s
        )
        """,
        (table_name,),
    )
    return bool(cursor.fetchone()[0])


def load_player_data_quality():
    """Return observation counts without converting NULL values to zero."""
    with postgres_connection() as connection:
        with connection.cursor() as cursor:
            if not _table_exists(cursor, "player_match_stats"):
                return None
            cursor.execute(
                """
                SELECT COUNT(*),
                       COUNT(*) FILTER (WHERE minutes IS NULL),
                       COUNT(*) FILTER (WHERE minutes > 0),
                       COUNT(*) FILTER (WHERE minutes = 0)
                FROM public.player_match_stats
                """
            )
            total, minutes_unknown, appearances, zero_minutes = cursor.fetchone()

            rows = []
            for market in MARKETS:
                cursor.execute(
                    f"""
                    SELECT COUNT(*),
                           COUNT(*) FILTER (WHERE minutes > 0 AND {market} IS NOT NULL),
                           COUNT(*) FILTER (WHERE minutes > 0 AND {market} IS NULL),
                           COUNT(*) FILTER (WHERE minutes = 0),
                           COUNT(*) FILTER (WHERE minutes IS NULL)
                    FROM public.player_match_stats
                    """
                )
                count, known, unknown_appearance, no_minutes, minutes_null = cursor.fetchone()
                rows.append({
                    "Marché": MARKETS[market][0],
                    "Observations": count,
                    "Valeurs connues avec minutes > 0": known,
                    "Valeurs NULL avec minutes > 0": unknown_appearance,
                    "Minutes = 0": no_minutes,
                    "Minutes NULL": minutes_null,
                    "État": "À auditer" if market == "assists" else "Bloqué",
                })
    return {
        "total": total,
        "minutes_unknown": minutes_unknown,
        "appearances": appearances,
        "zero_minutes": zero_minutes,
        "markets": pd.DataFrame(rows),
    }


def render_player_predictions():
    st.header("👤 Pronostics joueurs")
    st.caption(
        "Les statistiques historiques sont contrôlées séparément des pronostics. "
        "Aucune probabilité n'est publiée tant qu'un modèle n'a pas passé un backtest chronologique."
    )
    try:
        quality = load_player_data_quality()
    except Exception as error:
        st.error(f"Lecture des données joueurs impossible : {error}")
        return

    if quality is None:
        st.warning(
            "La table player_match_stats est absente. Vérifie que la migration du module joueurs "
            "a été appliquée à PostgreSQL local."
        )
        return

    c1, c2, c3 = st.columns(3)
    c1.metric("Observations joueurs", f"{quality['total']:,}".replace(",", " "))
    c2.metric("Apparitions avec minutes > 0", f"{quality['appearances']:,}".replace(",", " "))
    c3.metric("Minutes inconnues", f"{quality['minutes_unknown']:,}".replace(",", " "))

    st.subheader("Contrôle de qualité par marché")
    st.dataframe(quality["markets"], use_container_width=True, hide_index=True)
    st.info(
        "Aucun pronostic joueur actif pour le moment. Les lignes avec minutes NULL restent "
        "inconnues : elles ne sont comptées ni comme une apparition positive ni comme une absence."
    )

    st.subheader("État des marchés")
    for key, (label, explanation) in MARKETS.items():
        if key == "assists":
            st.warning(f"**{label} — prototype non publiable.** {explanation}")
        else:
            st.caption(f"**{label} — en préparation.** {explanation}")
    st.caption(
        "Prochaine étape technique : construire les variables pré-match, effectuer une évaluation "
        "chronologique hors échantillon et vérifier la calibration avant toute activation."
    )
