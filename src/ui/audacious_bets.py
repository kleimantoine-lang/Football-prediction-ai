"""Match-first Paris Audacieux page.

The selected fixture is always analyzed first. Only markets backed by a
validated, match-specific model are allowed to produce probabilities.
"""
import pandas as pd
import streamlit as st

from src.database.postgres import postgres_connection
from src.statistics.calibrated_prediction import predict_calibrated_match
from src.statistics.audacious_bets import build_goal_proposals


MARKET_STATUS = {
    "Buts": ("Disponible", "Probabilités issues du modèle de buts calibré."),
    "Cartons": ("En préparation", "Pas encore de données disciplinaires historiques fiables reliées aux équipes."),
    "Passes": ("En préparation", "Les statistiques joueurs existent, mais les participants du prochain match ne sont pas connus."),
    "Tirs": ("En préparation", "La couverture historique des tirs est trop incomplète pour publier des probabilités."),
    "Corners": ("En préparation", "Pas de données historiques de corners exploitables dans le modèle actuel."),
}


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


def _render_market_status():
    with st.expander("État des marchés disponibles", expanded=False):
        for name, (status, explanation) in MARKET_STATUS.items():
            if status == "Disponible":
                st.markdown(f"**{name} — {status}**")
            else:
                st.markdown(f"**{name} — {status}**")
            st.caption(explanation)


def render_audacious_bets(registry=None):
    st.header("🔥 Paris Audacieux")
    st.caption(
        "Choisis une rencontre, puis un marché. Les scénarios les plus risqués "
        "sont affichés en premier. Aucune cote bookmaker n'est inventée."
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

    st.markdown(f"### {selected['home_team']} – {selected['away_team']}")
    st.caption(
        f"{selected['competition']} · "
        f"{selected['match_date'].strftime('%d/%m/%Y %H:%M') if hasattr(selected['match_date'], 'strftime') else selected['match_date']}"
    )

    market = st.selectbox(
        "2. Choisis le marché à analyser",
        ["Tous les marchés disponibles", "Buts", "Cartons", "Passes", "Tirs", "Corners"],
        key="audacious_market",
    )
    _render_market_status()

    if market in ("Cartons", "Passes", "Tirs", "Corners"):
        status, explanation = MARKET_STATUS[market]
        st.info(f"{market} — {status}. {explanation}")
        st.caption(
            "Ce marché apparaîtra ici dès que les données permettront une estimation "
            "pré-match sérieuse. En attendant, aucune proposition artificielle n'est affichée."
        )
        return

    if registry is None or not getattr(registry, "calibrators", None):
        st.warning(
            "Les calibrateurs ne sont pas disponibles. Les propositions de buts "
            "restent désactivées plutôt que d'afficher des probabilités brutes."
        )
        return

    if st.button(
        "🎯 Générer les propositions pour ce match",
        type="primary",
        use_container_width=True,
        key="generate_audacious_match_proposals",
    ):
        try:
            with st.spinner("Analyse de l'historique des deux équipes..."):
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
        st.info("Lance la génération pour afficher les propositions de cette rencontre.")
        return

    result = saved["result"]
    coverage = result["data_coverage"]
    st.warning(
        "Estimations expérimentales : une probabilité n'est pas une garantie. "
        "La cote juste est une référence mathématique issue du modèle, pas une cote "
        "Winamax/Betclic. Aucune valeur (EV) n'est calculée sans cote réelle saisie."
    )
    st.caption(
        f"Couverture historique : {coverage['level']} · "
        f"{coverage['league_matches']} matchs du championnat · "
        f"calibrateurs chargés : {result['calibration_loaded']}"
    )

    st.markdown("#### 3. Propositions pour cette rencontre")
    proposals = build_goal_proposals(result["calibrated_probabilities"])
    if not proposals:
        st.info("Le modèle n'a fourni aucune probabilité exploitable pour ce match.")
        return

    for proposal in proposals:
        with st.container(border=True):
            left, right = st.columns([3, 1])
            left.markdown(f"**{proposal['label']}**")
            left.caption(proposal["explanation"])
            left.caption(f"Risque estimé : **{proposal['risk']}**")
            right.metric("Probabilité modèle", f"{proposal['probability']:.1%}")
            right.metric("Cote juste indicative", f"{proposal['fair_odds']:.2f}")
            st.caption(
                "Compare cette référence à une cote réelle chez ton bookmaker. "
                "Une cote élevée augmente aussi le risque de perte."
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
