"""Streamlit page for upcoming fixtures and match predictions."""
import sqlite3

import pandas as pd
import streamlit as st

from src.statistics.calibrated_prediction import predict_calibrated_match


def load_upcoming_matches(db_path, competition=None, limit=250):
    query = """
        SELECT m.id, m.match_date, m.competition,
               home.name AS home_team, away.name AS away_team,
               m.home_team_id, m.away_team_id
        FROM matches AS m
        JOIN teams AS home ON home.id = m.home_team_id
        JOIN teams AS away ON away.id = m.away_team_id
        WHERE date(m.match_date) >= date('now')
          AND (m.home_goals IS NULL OR m.away_goals IS NULL
               OR lower(m.status) IN ('scheduled', 'not started', 'timed'))
    """
    params = []
    if competition and competition != "Tous":
        query += " AND m.competition = ?"
        params.append(competition)
    query += " ORDER BY date(m.match_date), m.competition, home.name LIMIT ?"
    params.append(limit)

    with sqlite3.connect(db_path) as connection:
        return pd.read_sql_query(query, connection, params=params)


def _render_team_statistics(result, home_team, away_team):
    """Affiche les moyennes pondérées et les tailles d'échantillon."""
    stats = result["team_statistics"]
    rows = []

    for team_label, key in ((home_team, "home"), (away_team, "away")):
        team = stats[key]
        rows.append({
            "Équipe": team_label,
            "Matchs récents utilisés": team["recent_matches"],
            "Buts marqués / match (récents)": f"{team['recent_scored']:.2f}",
            "Buts encaissés / match (récents)": f"{team['recent_conceded']:.2f}",
            "Matchs au même emplacement": team["venue_matches"],
            "Buts marqués / match (domicile/extérieur)": f"{team['venue_scored']:.2f}",
            "Buts encaissés / match (domicile/extérieur)": f"{team['venue_conceded']:.2f}",
        })

    st.subheader("📊 Statistiques historiques des équipes")
    st.caption(
        "Moyennes pondérées : les matchs les plus récents comptent davantage. "
        "La colonne domicile/extérieur ne retient que les matchs joués dans le même contexte que la rencontre à analyser."
    )
    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)


def _render_data_coverage(result):
    """Affiche la couverture historique sans la présenter comme une probabilité."""
    coverage = result["data_coverage"]
    st.subheader("🧭 Couverture des données historiques")

    if coverage["level"] == "Élevée":
        st.success(f"Couverture {coverage['level'].lower()}")
    elif coverage["level"] == "Moyenne":
        st.info(f"Couverture {coverage['level'].lower()}")
    else:
        st.warning(f"Couverture {coverage['level'].lower()}")

    st.write(coverage["explanation"])
    st.caption(
        f"Échantillon du championnat : {coverage['league_matches']} matchs terminés "
        f"avant le {result['as_of_date']}. Cet indicateur mesure le volume de données, "
        "pas les chances de réussite du pronostic."
    )


def render_upcoming_matches(db_path, registry):
    st.header("📅 Matchs à venir")
    st.write(
        "Calendrier issu de la synchronisation OpenFootball. "
        "Les statistiques et probabilités sont calculées à partir des résultats "
        "historiques disponibles dans notre base."
    )

    competitions = [
        "Tous", "Premier League", "Liga", "Serie A", "Bundesliga", "Ligue 1"
    ]
    selected_competition = st.selectbox("Championnat", competitions)
    matches = load_upcoming_matches(db_path, selected_competition)

    col1, col2 = st.columns(2)
    col1.metric("Matchs à venir enregistrés", len(matches))
    col2.metric(
        "Prochaine rencontre",
        matches.iloc[0]["match_date"] if not matches.empty else "Non disponible",
    )

    st.caption(
        "Source gratuite : OpenFootball. Les calendriers peuvent être incomplets "
        "ou publiés tardivement selon les compétitions."
    )

    if matches.empty:
        st.info(
            "Aucun match à venir n'est actuellement présent dans la base. "
            "Lance le workflow de synchronisation GitHub Actions ou vérifie "
            "la disponibilité des fichiers de saison OpenFootball."
        )
        return

    display = matches[["match_date", "competition", "home_team", "away_team"]].copy()
    display.columns = ["Date", "Championnat", "Domicile", "Extérieur"]
    st.dataframe(display, use_container_width=True, hide_index=True)

    st.markdown("---")
    st.subheader("🎯 Analyser une rencontre")

    options = {
        f"{row.match_date} · {row.competition} · {row.home_team} - {row.away_team}": row
        for row in matches.itertuples(index=False)
    }
    selected_label = st.selectbox("Rencontre", list(options))
    selected = options[selected_label]

    if st.button("Calculer les probabilités", type="primary", use_container_width=True):
        if registry is None:
            st.error("Les calibrateurs ne sont pas disponibles.")
            return

        try:
            with st.spinner("Analyse des données historiques..."):
                with sqlite3.connect(db_path) as connection:
                    result = predict_calibrated_match(
                        cursor=connection.cursor(),
                        home_team_id=int(selected.home_team_id),
                        away_team_id=int(selected.away_team_id),
                        competition=selected.competition,
                        as_of_date=selected.match_date,
                        registry=registry,
                    )

            st.subheader(f"{selected.home_team} — {selected.away_team}")
            st.caption(
                f"{result['competition']} · Historique arrêté au {result['as_of_date']} "
                "(seuls les matchs antérieurs sont utilisés)"
            )

            c1, c2, c3 = st.columns(3)
            c1.metric("Buts attendus domicile", f"{result['lambda_home']:.2f}")
            c2.metric("Buts attendus extérieur", f"{result['lambda_away']:.2f}")
            c3.metric("Total attendu", f"{result['total_expected_goals']:.2f}")

            _render_team_statistics(result, selected.home_team, selected.away_team)
            _render_data_coverage(result)

            st.markdown("---")
            st.subheader("🎯 Probabilités des marchés")
            labels = {
                "over_1.5": "Over 1,5 buts",
                "over_2.5": "Over 2,5 buts",
                "over_3.5": "Over 3,5 buts",
                "btts": "BTTS — Oui",
            }
            rows = []
            for market, label in labels.items():
                raw = result["raw_probabilities"][market]
                calibrated = result["calibrated_probabilities"][market]
                rows.append({
                    "Marché": label,
                    "Probabilité brute": f"{raw:.1%}",
                    "Probabilité calibrée": f"{calibrated:.1%}",
                })
            st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

            st.info(
                "Une probabilité est une estimation, pas une garantie. "
                "La couverture historique indique la quantité de données disponible, "
                "pas la fiabilité statistique du modèle."
            )
        except Exception as error:
            st.warning(f"Analyse indisponible pour ce match : {error}")
