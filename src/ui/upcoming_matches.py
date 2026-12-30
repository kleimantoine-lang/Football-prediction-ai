"""Clean, goal-only match analysis screen."""
import pandas as pd
import streamlit as st

from src.database.postgres import postgres_connection
from src.statistics.calibrated_prediction import (
    calculate_value_bets,
    predict_calibrated_match,
)
from src.statistics.prediction_history import save_prediction


MARKETS = {
    "over_1.5": {
        "title": "Over 1.5",
        "subtitle": "Au moins 2 buts dans le match",
    },
    "over_2.5": {
        "title": "Over 2.5",
        "subtitle": "Au moins 3 buts dans le match",
    },
    "over_3.5": {
        "title": "Over 3.5",
        "subtitle": "Au moins 4 buts dans le match",
    },
    "btts": {
        "title": "BTTS",
        "subtitle": "Les deux équipes marquent",
    },
}


def _upcoming_where_clause(competition=None):
    """Build the shared filter for future fixtures."""
    query = """
        FROM public.matches AS m
        JOIN public.teams AS home ON home.id = m.home_team_id
        JOIN public.teams AS away ON away.id = m.away_team_id
        WHERE m.match_date >= CURRENT_DATE
          AND m.home_goals IS NULL
          AND m.away_goals IS NULL
          AND lower(COALESCE(m.status, 'scheduled'))
              IN ('scheduled', 'not started', 'timed', '')
    """
    params = []
    if competition and competition != "Tous":
        query += " AND m.competition = %s"
        params.append(competition)
    return query, params


def load_upcoming_competitions():
    """Return every competition that currently has upcoming fixtures."""
    query, params = _upcoming_where_clause()
    with postgres_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT DISTINCT m.competition " + query
                + " ORDER BY m.competition",
                params,
            )
            return [row[0] for row in cursor.fetchall() if row[0]]


def count_upcoming_matches(competition=None):
    """Count all upcoming fixtures matching the selected competition."""
    query, params = _upcoming_where_clause(competition)
    with postgres_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) " + query, params)
            return int(cursor.fetchone()[0])


def load_upcoming_matches(competition=None, limit=100, offset=0):
    """Return one page of future fixtures that do not yet have a final score."""
    query, params = _upcoming_where_clause(competition)
    query = (
        "SELECT m.id, m.match_date, m.competition, "
        "home.name AS home_team, away.name AS away_team, "
        "m.home_team_id, m.away_team_id " + query
        + " ORDER BY m.match_date, m.competition, home.name "
        + " LIMIT %s OFFSET %s"
    )
    params.extend([int(limit), int(offset)])
    with postgres_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(query, params)
            rows = cursor.fetchall()
    return pd.DataFrame(
        rows,
        columns=[
            "id", "match_date", "competition", "home_team", "away_team",
            "home_team_id", "away_team_id",
        ],
    )


def _match_label(row):
    match_date = row.match_date
    date_label = (
        match_date.strftime("%d/%m/%Y · %H:%M")
        if hasattr(match_date, "strftime")
        else str(match_date)
    )
    return f"{date_label}  |  {row.competition}  |  {row.home_team} – {row.away_team}"


def _render_team_context(result, home_team, away_team):
    stats = result["team_statistics"]
    rows = []
    for label, key in ((home_team, "home"), (away_team, "away")):
        team = stats[key]
        rows.append({
            "Équipe": label,
            "Matchs récents": team["recent_matches"],
            "Buts marqués / match": round(team["recent_scored"], 2),
            "Buts encaissés / match": round(team["recent_conceded"], 2),
            "Matchs domicile / extérieur": team["venue_matches"],
        })
    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
    coverage = result["data_coverage"]
    st.caption(
        f"Couverture historique : {coverage['level'].lower()} · "
        f"{coverage['league_matches']} matchs du championnat disponibles avant la rencontre."
    )


def _read_bookmaker_odds(match_id):
    """Keep the odds entry optional and compact."""
    odds = {"Winamax": {}, "Betclic": {}}
    with st.expander("Comparer avec une cote bookmaker (facultatif)", expanded=False):
        bookmaker = st.selectbox(
            "Bookmaker",
            ["Winamax", "Betclic"],
            key=f"bookmaker_{match_id}",
        )
        cols = st.columns(4)
        for column, (market, details) in zip(cols, MARKETS.items()):
            value = column.number_input(
                details["title"],
                min_value=0.0,
                max_value=1000.0,
                value=0.0,
                step=0.05,
                format="%.2f",
                key=f"odds_{match_id}_{bookmaker}_{market}",
                help="Laisse 0 si tu n'as pas cette cote.",
            )
            if value > 1.0:
                odds[bookmaker][market] = value
    return odds


def _render_market_results(result, bookmaker_odds, calibrated):
    probabilities = (
        result["calibrated_probabilities"] if calibrated
        else result["raw_probabilities"]
    )
    st.markdown("### Probabilités des marchés")
    st.caption(
        "Probabilités calibrées avec le registre validé."
        if calibrated
        else "Calibration indisponible : affichage des probabilités brutes du modèle."
    )

    best_values = {}
    for odds_by_market in bookmaker_odds.values():
        values = calculate_value_bets(probabilities, odds_by_market)
        for market, value in values.items():
            current = best_values.get(market)
            if current is None or value["expected_value"] > current["expected_value"]:
                best_values[market] = value

    cols = st.columns(2)
    for index, (market, details) in enumerate(MARKETS.items()):
        probability = max(0.0, min(1.0, float(probabilities[market])))
        value = best_values.get(market)
        with cols[index % 2]:
            with st.container(border=True):
                st.markdown(f"#### {details['title']}")
                st.caption(details["subtitle"])
                st.metric("Probabilité estimée", f"{probability:.1%}")
                st.progress(probability)
                if value:
                    st.caption(
                        f"Cote saisie : {value['bookmaker_odds']:.2f} · "
                        f"Cote juste estimée : {value['fair_odds']:.2f}"
                    )
                    ev = value["expected_value"]
                    if ev > 0:
                        st.success(f"Écart théorique positif : {ev:+.1%}")
                    else:
                        st.warning(f"Écart théorique : {ev:+.1%}")
                else:
                    st.caption("Aucune cote saisie pour ce marché.")


def render_upcoming_matches(registry):
    st.markdown('<div class="eyebrow">CENTRE D’ANALYSE</div>', unsafe_allow_html=True)
    st.title("Analyser un match")
    st.caption(
        "Choisis une rencontre. Le moteur estime les buts attendus et les quatre marchés de buts."
    )

    try:
        competitions = ["Tous"] + load_upcoming_competitions()
    except Exception as error:
        st.error(f"Impossible de charger les championnats : {error}")
        return

    filter_col, count_col = st.columns([2, 1])
    selected_competition = filter_col.selectbox(
        "Championnat",
        competitions,
        key="match_competition_filter",
    )
    try:
        total_matches = count_upcoming_matches(selected_competition)
    except Exception as error:
        st.error(f"Impossible de compter les rencontres : {error}")
        return

    count_col.metric("Rencontres disponibles", total_matches)
    if total_matches == 0:
        st.info("Aucun match à venir pour ce championnat.")
        return

    page_size = 100
    page_count = (total_matches + page_size - 1) // page_size
    page_key = f"match_page_{selected_competition}"
    page = st.selectbox(
        "Page de rencontres",
        options=list(range(1, page_count + 1)),
        format_func=lambda value: f"Page {value} / {page_count}",
        key=page_key,
    )
    try:
        filtered = load_upcoming_matches(
            competition=selected_competition,
            limit=page_size,
            offset=(page - 1) * page_size,
        )
    except Exception as error:
        st.error(f"Impossible de charger les rencontres : {error}")
        return

    labels = {
        int(row.id): _match_label(row)
        for row in filtered.itertuples(index=False)
    }
    selected_id = st.selectbox(
        "Rencontre",
        options=list(labels),
        format_func=lambda match_id: labels[match_id],
        key="selected_goal_match",
    )
    selected = filtered.loc[filtered["id"] == selected_id].iloc[0]

    st.markdown(
        f"""
        <div class="market-card">
          <div class="eyebrow">{selected['competition']}</div>
          <h2 style="margin:.45rem 0">{selected['home_team']} <span style="color:#35D6C3">vs</span> {selected['away_team']}</h2>
          <div class="muted">{_match_label(selected)}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    bookmaker_odds = _read_bookmaker_odds(int(selected_id))
    if st.button("Lancer l'analyse", type="primary", use_container_width=True):
        if registry is None:
            st.error("Le moteur de prédiction n'est pas disponible.")
            return
        try:
            with st.spinner("Analyse des résultats historiques des deux équipes…"):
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
                    prediction_id = save_prediction(
                        connection=connection,
                        match_id=int(selected_id),
                        competition=selected["competition"],
                        home_team=selected["home_team"],
                        away_team=selected["away_team"],
                        as_of_date=selected["match_date"],
                        result=result,
                        bookmaker_odds={
                            name: values for name, values in bookmaker_odds.items()
                            if values
                        },
                    )
            st.session_state["goal_analysis"] = {
                "match_id": int(selected_id),
                "result": result,
                "prediction_id": prediction_id,
                "odds": bookmaker_odds,
            }
        except Exception as error:
            st.error(f"Analyse impossible : {error}")
            return

    saved = st.session_state.get("goal_analysis")
    if not saved or saved["match_id"] != int(selected_id):
        st.info("Lance l'analyse pour afficher les estimations de cette rencontre.")
        return

    result = saved["result"]
    calibrated = bool(getattr(registry, "calibrators", {}))
    st.write("")
    st.markdown("### Buts attendus")
    home_col, away_col, total_col = st.columns(3)
    home_col.metric(selected["home_team"], f"{result['lambda_home']:.2f}")
    away_col.metric(selected["away_team"], f"{result['lambda_away']:.2f}")
    total_col.metric("Total estimé", f"{result['total_expected_goals']:.2f}")
    st.caption(
        "Les buts attendus sont des moyennes statistiques, pas un score exact prédit."
    )

    _render_market_results(result, saved["odds"], calibrated)

    with st.expander("Comprendre l'analyse et les données utilisées"):
        _render_team_context(result, selected["home_team"], selected["away_team"])
        st.caption(
            "Les probabilités décrivent une estimation statistique. "
            "Elles ne garantissent ni le résultat ni la rentabilité d'un pari."
        )
    st.caption(f"Analyse enregistrée · Référence #{saved['prediction_id']}")
