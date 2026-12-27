"""Goal-only Paris Audacieux page with calibrated probabilities and price checks."""
import pandas as pd
import streamlit as st

from src.database.postgres import postgres_connection
from src.statistics.calibrated_prediction import predict_calibrated_match
from src.statistics.audacious_bets import (
    build_goal_proposals,
    compare_bookmaker_prices,
    keep_only_calibrated_probabilities,
)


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


def _render_bookmaker_comparison(proposal, match_id):
    """Compare only decimal prices explicitly entered by the user."""
    key_prefix = f"audacious_odds_{match_id}_{proposal['market']}"
    st.caption(
        "Saisis les cotes décimales réellement affichées par tes bookmakers. "
        "Laisse 0 si tu n'as pas la cote."
    )
    winamax_col, betclic_col = st.columns(2)
    winamax = winamax_col.number_input(
        "Winamax", min_value=0.0, value=0.0, step=0.05,
        format="%.2f", key=f"{key_prefix}_winamax",
    )
    betclic = betclic_col.number_input(
        "Betclic", min_value=0.0, value=0.0, step=0.05,
        format="%.2f", key=f"{key_prefix}_betclic",
    )

    comparison = compare_bookmaker_prices(
        proposal["probability"],
        {
            "Winamax": winamax if winamax > 1.0 else None,
            "Betclic": betclic if betclic > 1.0 else None,
        },
    )
    if not comparison["bookmakers"]:
        st.info("Aucune cote saisie : impossible de calculer une EV.")
        return

    best = comparison["best_bookmaker"]
    metrics = comparison["bookmakers"][best]
    st.markdown(
        f"**Meilleure cote saisie : {best} — {metrics['bookmaker_odds']:.2f}**"
    )
    st.caption(
        f"EV théorique : {metrics['expected_value']:+.1%} · "
        f"Écart de probabilité brut : {metrics['probability_edge']:+.1%}"
    )
    if metrics["expected_value"] > 0:
        st.success(
            "EV mathématique positive selon la probabilité du modèle. "
            "Ce n'est pas une preuve de value bet : l'incertitude du modèle "
            "et la marge bookmaker ne sont pas corrigées ici."
        )
    else:
        st.warning(
            "La cote saisie ne dépasse pas la cote juste estimée par le modèle."
        )
    st.caption(
        "Les cotes saisies restent temporaires dans cette session et ne sont "
        "pas enregistrées dans l'historique."
    )


def render_audacious_bets(registry=None):
    st.header("🔥 Paris Audacieux")
    st.caption(
        "Analyse exclusivement les marchés de buts : Over 1.5, Over 2.5, "
        "Over 3.5 et BTTS. Les scénarios les moins probables apparaissent "
        "en premier. Aucune cote bookmaker n'est inventée."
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

    if registry is None or not getattr(registry, "calibrators", None):
        st.warning(
            "Les calibrateurs ne sont pas disponibles. Les propositions restent "
            "désactivées plutôt que d'afficher des probabilités brutes."
        )
        return

    if st.button(
        "🎯 Générer les propositions de buts",
        type="primary",
        use_container_width=True,
        key="generate_audacious_match_proposals",
    ):
        try:
            with st.spinner("Analyse de l'historique des deux équipes..."):
                with postgres_connection() as connection:
                    with connection.cursor() as cursor:
                        result = predict_calibrated_match(
                            cursor=cursor,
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
        "La cote juste est une référence mathématique issue du modèle, pas une "
        "cote bookmaker. L'EV dépend directement de la fiabilité de la probabilité."
    )
    home_stats = result["team_statistics"]["home"]
    away_stats = result["team_statistics"]["away"]
    st.caption(
        f"Couverture historique : {coverage['level']} · "
        f"{coverage['league_matches']} matchs du championnat · "
        f"calibrateurs chargés : {result['calibration_loaded']}"
    )
    st.caption(
        "Pondération domicile/extérieur : "
        f"{selected['home_team']} {home_stats['venue_weight']:.0%} contexte / "
        f"{home_stats['general_weight']:.0%} général · "
        f"{selected['away_team']} {away_stats['venue_weight']:.0%} contexte / "
        f"{away_stats['general_weight']:.0%} général."
    )

    calibrated = keep_only_calibrated_probabilities(
        result["calibrated_probabilities"], registry, selected["competition"]
    )
    proposals = build_goal_proposals(calibrated)
    if not proposals:
        st.info(
            "Aucune probabilité de buts calibrée et exploitable n'est disponible "
            "pour ce championnat et ce match."
        )
        return

    st.markdown("#### 2. Propositions pour cette rencontre")
    for proposal in proposals:
        with st.container(border=True):
            left, right = st.columns([3, 1])
            left.markdown(f"**{proposal['label']}**")
            left.caption(proposal["explanation"])
            left.caption(
                f"Risque de perte estimé : **{proposal['loss_probability']:.1%}** "
                f"({proposal['risk']})"
            )
            right.metric("Probabilité modèle", f"{proposal['probability']:.1%}")
            right.metric("Cote juste indicative", f"{proposal['fair_odds']:.2f}")
            _render_bookmaker_comparison(proposal, int(selected_id))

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
