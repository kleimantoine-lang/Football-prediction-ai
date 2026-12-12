"""Match-first Paris Audacieux page.

Only goal markets currently backed by the existing calibrated match model are
proposed. Other markets are explicitly marked unavailable until reliable
match-specific inputs exist.
"""
import pandas as pd
import streamlit as st

from src.database.postgres import postgres_connection
from src.statistics.calibrated_prediction import predict_calibrated_match
from src.statistics.audacious_bets import build_goal_proposals


def load_upcoming_matches(limit=300):
    """Load selectable upcoming fixtures from the local PostgreSQL database."""
    query = """
        SELECT m.id, m.match_date, m.competition,
               home.name AS home_team, away.name AS away_team,
               m.home_team_id, m.away_team_id
        FROM public.matches AS m
        JOIN public.teams AS home ON home.id = m.home_team_id
        JOIN public.teams AS away ON away.id = m.away_team_id
        WHERE m.match_date >= CURRENT_DATE
          AND (m.home_goals IS NULL OR m.away_goals IS NULL)
          AND lower(COALESCE(m.status, 'scheduled'))
              IN ('scheduled', 'not started', 'timed', '')
        ORDER BY m.match_date, m.competition, home.name
        LIMIT %s
    """
    with postgres_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(query, (int(limit),))
            rows = cursor.fetchall()
    return pd.DataFrame(
        rows,
        columns=[
            "id", "match_date", "competition", "home_team", "away_team",
            "home_team_id", "away_team_id",
        ],
    )


def _render_unsupported_market(market):
    messages = {
        "Cartons": (
            "Le site ne possède pas encore de statistiques disciplinaires "
            "historiques suffisamment fiables et reliées aux équipes de ce match."
        ),
        "Passes décisives": (
            "Les statistiques historiques des joueurs existent, mais les compositions "
            "et joueurs susceptibles de participer à ce match ne sont pas connus. "
            "Je ne vais donc pas inventer de passeur."
        ),
        "Tirs": (
            "Les données de tirs sont trop incomplètes pour produire une proposition "
            "sérieuse à ce stade."
        ),
        "Corners": (
            "Aucune source de corners exploitable n'est actuellement reliée au modèle."
        ),
    }
    st.info(messages[market])


def render_audacious_bets(registry=None):
    st.header("🔥 Paris Audacieux")
    st.caption(
        "Sélectionne une rencontre : les propositions sont construites pour ce match, "
        "à partir des données historiques disponibles."
    )

    try:
        matches = load_upcoming_matches()
    except Exception as error:
        st.error(f"Impossible de charger les prochains matchs : {error}")
        return

    if matches.empty:
        st.info("Aucun match à venir disponible dans PostgreSQL local.")
        return

    labels = {
        int(row.id): (
            f"{row.match_date:%d/%m/%Y %H:%M} · {row.competition} · "
            f"{row.home_team} – {row.away_team}"
        )
        for row in matches.itertuples(index=False)
    }
    selected_id = st.selectbox(
        "1. Sélectionne un match",
        options=list(labels),
        format_func=lambda match_id: labels[match_id],
        key="audacious_selected_match",
    )
    selected = matches.loc[matches["id"] == selected_id].iloc[0]

    st.markdown(
        f"### {selected['home_team']} – {selected['away_team']}"
    )
    st.caption(
        f"{selected['competition']} · "
        f"{selected['match_date'].strftime('%d/%m/%Y %H:%M') if hasattr(selected['match_date'], 'strftime') else selected['match_date']}"
    )

    market = st.selectbox(
        "2. Quel type de pari veux-tu explorer ?",
        ["Tous les marchés disponibles", "Buts", "Cartons", "Passes décisives", "Tirs", "Corners"],
        key="audacious_market",
    )

    if market in ("Cartons", "Passes décisives", "Tirs", "Corners"):
        _render_unsupported_market(market)
        st.caption(
            "Ces marchés seront activés lorsqu'une donnée pré-match fiable sera disponible. "
            "Aucune cote ni probabilité ne sera fabriquée pour remplir la page."
        )
        return

    if registry is None or not getattr(registry, "calibrators", None):
        st.warning(
            "Les calibrateurs ne sont pas disponibles. Les propositions de buts "
            "restent désactivées plutôt que d'afficher des probabilités brutes comme "
            "si elles étaient validées."
        )
        return

    if st.button("🎯 Générer les propositions pour ce match", type="primary", use_container_width=True):
        try:
            with st.spinner("Analyse des résultats historiques des deux équipes..."):
                with postgres_connection() as connection:
                    result = predict_calibrated_match(
                        cursor=connection.cursor(),
                        home_team_id=int(selected["home_team_id"]),
                        away_team_id=int(selected["away_team_id"]),
                        competition=selected["competition"],
                        as_of_date=selected["match_date"],
                        registry=registry,
                    )
            st.session_state["audacious_result"] = {
                "match_id": int(selected_id),
                "result": result,
            }
        except Exception as error:
            st.session_state.pop("audacious_result", None)
            st.error(f"Analyse impossible pour ce match : {error}")
            return

    saved = st.session_state.get("audacious_result")
    if not saved or saved["match_id"] != int(selected_id):
        st.info("Choisis un match puis lance la génération pour afficher ses propositions.")
        return

    result = saved["result"]
    coverage = result["data_coverage"]
    st.warning(
        "Les estimations restent expérimentales. La couverture historique mesure le "
        "volume de données, pas la fiabilité garantie d'un pari. Les cotes bookmaker "
        "ne sont pas récupérées automatiquement."
    )
    st.caption(
        f"Couverture historique : {coverage['level']} · "
        f"{coverage['league_matches']} matchs du championnat · "
        f"calibrateurs chargés : {result['calibration_loaded']}"
    )

    st.markdown("#### 3. Propositions pour cette rencontre")
    proposals = build_goal_proposals(result["calibrated_probabilities"])
    if not proposals:
        st.info("Aucune proposition ne franchit les critères de génération pour ce match.")
        return

    for proposal in proposals:
        with st.container(border=True):
            left, right = st.columns([4, 1])
            left.markdown(f"**{proposal['label']}**")
            left.caption(proposal["explanation"])
            right.metric("Estimation modèle", f"{proposal['probability']:.1%}")
            st.caption(
                f"Niveau de risque : {proposal['risk']} · "
                "Cote bookmaker : à renseigner / vérifier chez l'opérateur."
            )

    with st.expander("Voir les statistiques qui expliquent les propositions"):
        stats = result["team_statistics"]
        st.dataframe(
            pd.DataFrame([
                {
                    "Équipe": selected["home_team"],
                    "Matchs récents": stats["home"]["recent_matches"],
                    "Matchs domicile/extérieur": stats["home"]["venue_matches"],
                    "Buts marqués récents / match": round(stats["home"]["recent_scored"], 2),
                    "Buts encaissés récents / match": round(stats["home"]["recent_conceded"], 2),
                },
                {
                    "Équipe": selected["away_team"],
                    "Matchs récents": stats["away"]["recent_matches"],
                    "Matchs domicile/extérieur": stats["away"]["venue_matches"],
                    "Buts marqués récents / match": round(stats["away"]["recent_scored"], 2),
                    "Buts encaissés récents / match": round(stats["away"]["recent_conceded"], 2),
                },
            ]),
            use_container_width=True,
            hide_index=True,
        )
