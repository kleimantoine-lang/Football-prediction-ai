"""Match-first Paris Audacieux page with explicit bookmaker-price comparison.

Only calibrated goal markets are published. Cards and shots stay disabled
until match-level data and a chronologically validated model are available.
"""
import pandas as pd
import streamlit as st

from src.database.postgres import postgres_connection
from src.statistics.calibrated_prediction import predict_calibrated_match
from src.statistics.audacious_bets import (
    build_goal_proposals,
    compare_bookmaker_prices,
    keep_only_calibrated_probabilities,
)


MARKET_STATUS = {
    "Buts": ("Disponible", "Propositions calculées avec le modèle de buts calibré."),
    "Cartons": (
        "Bloqué par les données",
        "Aucune statistique historique de cartons n'est présente dans la base locale.",
    ),
    "Tirs": (
        "Bloqué par la qualité des données",
        "Les tirs ne sont pas disponibles au niveau du match et les statistiques "
        "joueurs comportent trop de valeurs inconnues.",
    ),
}


@st.cache_data(ttl=300)
def load_market_data_quality():
    """Inspecter les champs et la couverture des marchés sans modifier la base."""
    card_terms = ("card", "yellow", "red", "booking")
    shot_terms = ("shot", "shots")
    with postgres_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT table_name, column_name
                FROM information_schema.columns
                WHERE table_schema = 'public'
                  AND table_name IN ('matches', 'player_match_stats')
                ORDER BY table_name, ordinal_position
                """
            )
            columns = cursor.fetchall()
            match_columns = {name for table, name in columns if table == "matches"}
            player_columns = {
                name for table, name in columns if table == "player_match_stats"
            }
            match_cards = sorted(
                name for name in match_columns
                if any(term in name.lower() for term in card_terms)
            )
            player_cards = sorted(
                name for name in player_columns
                if any(term in name.lower() for term in card_terms)
            )
            match_shots = sorted(
                name for name in match_columns
                if any(term in name.lower() for term in shot_terms)
            )
            player_shots = sorted(
                name for name in player_columns
                if any(term in name.lower() for term in shot_terms)
            )
            shot_counts = {}
            if "minutes" in player_columns:
                for field in ("total_shots", "shots_on_target"):
                    if field in player_columns:
                        cursor.execute(
                            f"""
                            SELECT
                                COUNT(*) FILTER (
                                    WHERE minutes > 0 AND {field} IS NOT NULL
                                ),
                                COUNT(*) FILTER (
                                    WHERE minutes > 0 AND {field} IS NULL
                                )
                            FROM public.player_match_stats
                            """
                        )
                        known, unknown = cursor.fetchone()
                        shot_counts[field] = {
                            "known": int(known),
                            "unknown": int(unknown),
                        }
    return {
        "match_cards": match_cards,
        "player_cards": player_cards,
        "match_shots": match_shots,
        "player_shots": player_shots,
        "shot_counts": shot_counts,
    }


def _render_market_status(audit):
    with st.expander("État des 3 marchés et qualité des données", expanded=False):
        st.markdown("**Buts — Disponible**")
        st.caption("Le modèle de buts existant peut analyser le match sélectionné.")
        st.markdown("**Cartons — Bloqué par les données**")
        card_fields = audit["match_cards"] + audit["player_cards"]
        if card_fields:
            st.caption(f"Champs détectés : {', '.join(card_fields)}")
        else:
            st.caption(
                "Aucun champ cartons détecté dans matches ou player_match_stats. "
                "Pas de prédiction publiée pour éviter d'inventer des statistiques."
            )
        st.markdown("**Tirs — Bloqué par la qualité des données**")
        st.caption(
            "Champs match détectés : "
            + (", ".join(audit["match_shots"]) if audit["match_shots"] else "aucun")
        )
        for field, counts in audit["shot_counts"].items():
            st.caption(
                f"{field} : {counts['known']:,} valeurs connues et "
                f"{counts['unknown']:,} valeurs NULL parmi les joueurs ayant joué."
            )
        st.caption(
            "Les statistiques joueurs ne permettent pas de calculer le total d'une "
            "équipe pour un match : les valeurs NULL restent inconnues et les "
            "compositions futures ne sont pas connues."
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
    """Ask for real prices; never invent or persist bookmaker odds."""
    market = proposal["market"]
    key_prefix = f"audacious_odds_{match_id}_{market}"
    st.caption(
        "Saisis les cotes décimales réellement affichées par tes bookmakers. "
        "Laisse 0 si tu n'as pas la cote."
    )
    winamax_col, betclic_col = st.columns(2)
    winamax = winamax_col.number_input(
        "Winamax",
        min_value=0.0,
        value=0.0,
        step=0.05,
        format="%.2f",
        key=f"{key_prefix}_winamax",
    )
    betclic = betclic_col.number_input(
        "Betclic",
        min_value=0.0,
        value=0.0,
        step=0.05,
        format="%.2f",
        key=f"{key_prefix}_betclic",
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
    best_metrics = comparison["bookmakers"][best]
    st.markdown(
        f"**Meilleure cote saisie : {best} — {best_metrics['bookmaker_odds']:.2f}**"
    )
    st.caption(
        f"EV théorique : {best_metrics['expected_value']:+.1%} · "
        f"Écart de probabilité brut : {best_metrics['probability_edge']:+.1%}"
    )
    if best_metrics["expected_value"] > 0:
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
        "Sélectionne un match puis un marché : buts, cartons ou tirs. "
        "Les scénarios les moins probables sont présentés en premier. "
        "Aucune cote bookmaker n'est inventée."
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
        ["Buts", "Cartons", "Tirs"],
        key="audacious_market",
    )
    try:
        audit = load_market_data_quality()
    except Exception as error:
        st.error(f"Contrôle des données impossible : {error}")
        return
    _render_market_status(audit)

    if market in ("Cartons", "Tirs"):
        status, explanation = MARKET_STATUS[market]
        st.warning(f"{market} — {status}.")
        st.write(explanation)
        if market == "Cartons":
            st.caption(
                "Prochaine étape : ajouter une source historique fiable de cartons "
                "par match, puis entraîner et tester le modèle chronologiquement."
            )
        else:
            st.caption(
                "Prochaine étape : obtenir des statistiques de tirs complètes au "
                "niveau du match, puis valider le modèle avant publication."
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
        "Winamax/Betclic. L'EV dépend directement de la fiabilité de la probabilité."
    )
    st.caption(
        f"Couverture historique : {coverage['level']} · "
        f"{coverage['league_matches']} matchs du championnat · "
        f"calibrateurs chargés : {result['calibration_loaded']}"
    )

    st.markdown("#### 3. Propositions pour cette rencontre")
    calibrated_probabilities = keep_only_calibrated_probabilities(
        result["calibrated_probabilities"],
        registry,
        selected["competition"],
    )
    proposals = build_goal_proposals(calibrated_probabilities)
    if not proposals:
        st.info("Le modèle n'a fourni aucune probabilité exploitable pour ce match.")
        return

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
