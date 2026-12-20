"""Streamlit page for upcoming fixtures and match predictions."""
import json
from src.database.postgres import postgres_connection

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

from src.statistics.prediction_history import (
    ensure_prediction_history_schema,
    save_prediction,
)
from src.statistics.calibrated_prediction import (
    calculate_value_bets,
    predict_calibrated_match,
)
from src.ui.visual_components import (
    render_market_card,
    render_probability_legend,
)


def load_upcoming_matches(competition=None, limit=250):
    """Load upcoming, unfinished fixtures from PostgreSQL."""
    query = """
        SELECT m.id, m.match_date, m.competition,
               home.name AS home_team, away.name AS away_team,
               m.home_team_id, m.away_team_id
        FROM matches AS m
        JOIN teams AS home ON home.id = m.home_team_id
        JOIN teams AS away ON away.id = m.away_team_id
        WHERE m.match_date >= CURRENT_DATE
          AND (m.home_goals IS NULL OR m.away_goals IS NULL
               OR lower(m.status) IN ('scheduled', 'not started', 'timed'))
    """

    params = []
    if competition and competition != "Tous":
        query += " AND m.competition = %s"
        params.append(competition)

    query += " ORDER BY m.match_date, m.competition, home.name LIMIT %s"
    params.append(limit)

    with postgres_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(query, params)
            rows = cursor.fetchall()
            columns = [column.name for column in cursor.description]

    return pd.DataFrame(rows, columns=columns)


def load_prediction_for_reanalysis(prediction_id):
    """Retrieve an existing prediction and its associated match."""
    query = """
        SELECT
            p.id,
            p.created_at,
            p.competition,
            p.home_team,
            p.away_team,
            p.as_of_date,
            p.lambda_home,
            p.lambda_away,
            p.raw_probabilities_json,
            p.calibrated_probabilities_json,
            p.bookmaker_odds_json,
            m.id AS match_id,
            m.match_date,
            m.home_team_id,
            m.away_team_id,
            m.home_goals,
            m.away_goals,
            m.status
        FROM public.prediction_history AS p
        JOIN public.matches AS m ON m.id = p.match_id
        WHERE p.id = %s
    """

    with postgres_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(query, (int(prediction_id),))
            row = cursor.fetchone()

    if row is None:
        return None

    columns = [
        "id", "created_at", "competition", "home_team", "away_team",
        "as_of_date", "lambda_home", "lambda_away",
        "raw_probabilities_json", "calibrated_probabilities_json",
        "bookmaker_odds_json", "match_id", "match_date",
        "home_team_id", "away_team_id", "home_goals", "away_goals",
        "status",
    ]

    return dict(zip(columns, row))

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



def _render_prediction_history():
    """Affiche les prédictions enregistrées et les résultats réellement observés."""
    with postgres_connection() as connection:
        ensure_prediction_history_schema(connection)
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT id, created_at, competition, home_team, away_team,
                       calibrated_probabilities_json, bookmaker_odds_json,
                       actual_home_goals, actual_away_goals,
                       outcomes_json, profit_units_json, settled_at
                FROM public.prediction_history
                ORDER BY id DESC
                LIMIT 50
                """
            )
            rows = cursor.fetchall()
            cursor.execute(
                """
                SELECT calibrated_probabilities_json, outcomes_json, profit_units_json
                FROM public.prediction_history
                WHERE settled_at IS NOT NULL
                """
            )
            settled_rows = cursor.fetchall()

    st.markdown("---")
    st.subheader("🗂️ Historique des pronostics")
    st.caption(
        "Chaque calcul est conservé comme un instantané. Les résultats et les "
        "profits sont renseignés automatiquement lorsque la synchronisation "
        "quotidienne récupère le score final."
    )

    if not rows:
        st.info(
            "Aucun pronostic enregistré pour le moment. Lance une analyse "
            "dans Matchs à venir pour créer le premier enregistrement."
        )
        return

    market_labels = {
        "over_1.5": "Over 1,5",
        "over_2.5": "Over 2,5",
        "over_3.5": "Over 3,5",
        "btts": "BTTS Oui",
    }
    summary = {
        market: {"predictions": 0, "wins": 0, "priced_bets": 0, "profit": 0.0}
        for market in market_labels
    }
    for probabilities_json, outcomes_json, profits_json in settled_rows:
        outcomes = json.loads(outcomes_json or "{}")
        profits = json.loads(profits_json or "{}")
        for market in market_labels:
            if market in outcomes:
                summary[market]["predictions"] += 1
                summary[market]["wins"] += int(outcomes[market])
            # Current format stores one profit dictionary per bookmaker.
            # Legacy snapshots stored market -> profit directly.
            market_profit_values = []
            for bookmaker_profit in profits.values():
                if isinstance(bookmaker_profit, dict) and market in bookmaker_profit:
                    market_profit_values.append(float(bookmaker_profit[market]))
            if market in profits and not isinstance(profits[market], dict):
                market_profit_values.append(float(profits[market]))
            summary[market]["priced_bets"] += len(market_profit_values)
            summary[market]["profit"] += sum(market_profit_values)

    summary_rows = []
    for market, label in market_labels.items():
        item = summary[market]
        hit_rate = item["wins"] / item["predictions"] if item["predictions"] else None
        roi = item["profit"] / item["priced_bets"] if item["priced_bets"] else None
        summary_rows.append({
            "Marché": label,
            "Pronostics réglés": item["predictions"],
            "Réussite": f"{hit_rate:.1%}" if hit_rate is not None else "—",
            "Paris avec cote": item["priced_bets"],
            "Profit net (unités)": f"{item['profit']:+.2f}" if item["priced_bets"] else "—",
            "ROI (mise fixe 1 unité)": f"{roi:.1%}" if roi is not None else "—",
        })

    st.markdown("#### 📈 Performances observées")
    st.dataframe(pd.DataFrame(summary_rows), use_container_width=True, hide_index=True)
    st.caption(
        "Le taux de réussite porte sur tous les pronostics réglés. Le ROI ne "
        "porte que sur les pronostics pour lesquels une cote avait été saisie, "
        "avec une mise théorique fixe d'une unité par pari."
    )

    detail_rows = []
    for row in rows:
        (
            prediction_id, created_at, competition, home_team, away_team,
            probabilities_json, odds_json, home_goals, away_goals,
            outcomes_json, profits_json, settled_at,
        ) = row
        probabilities = json.loads(probabilities_json or "{}")
        score = (
            f"{home_goals}-{away_goals}"
            if home_goals is not None and away_goals is not None
            else "En attente"
        )
        detail_rows.append({
            "ID": prediction_id,
            "Date du pronostic": created_at.strftime("%Y-%m-%d %H:%M") if hasattr(created_at, "strftime") else str(created_at)[:16],
            "Championnat": competition,
            "Rencontre": f"{home_team} — {away_team}",
            "Score final": score,
            "Over 1,5": f"{probabilities.get('over_1.5', 0):.1%}",
            "Over 2,5": f"{probabilities.get('over_2.5', 0):.1%}",
            "Over 3,5": f"{probabilities.get('over_3.5', 0):.1%}",
            "BTTS": f"{probabilities.get('btts', 0):.1%}",
            "Statut": "Réglé" if settled_at else "En attente",
        })

    st.markdown("#### 🧾 Derniers pronostics enregistrés")
    st.dataframe(pd.DataFrame(detail_rows), use_container_width=True, hide_index=True)

    st.markdown("#### 🗑️ Supprimer un pronostic")
    st.caption(
        "La suppression retire uniquement la ligne choisie de l'historique des pronostics. "
        "Elle ne modifie ni le match, ni les équipes, ni les résultats sportifs."
    )
    prediction_options = {
        (
            f"#{row[0]} · {row[2]} · {row[3]} — {row[4]} · "
            f"{row[1].strftime('%d/%m/%Y %H:%M') if hasattr(row[1], 'strftime') else str(row[1])[:16]}"
        ): int(row[0])
        for row in rows
    }
    selected_prediction_label = st.selectbox(
        "Pronostic à supprimer",
        list(prediction_options),
        key="prediction_to_delete",
    )
    selected_prediction_id = prediction_options[selected_prediction_label]
    confirm_delete = st.checkbox(
        f"Je confirme la suppression définitive du pronostic #{selected_prediction_id}",
        key=f"confirm_delete_prediction_{selected_prediction_id}",
    )
    if st.button(
        "Supprimer ce pronostic",
        type="secondary",
        disabled=not confirm_delete,
        key="delete_selected_prediction",
    ):
        try:
            with postgres_connection() as connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        DELETE FROM public.prediction_history
                        WHERE id = %s
                        RETURNING id
                        """,
                        (selected_prediction_id,),
                    )
                    deleted = cursor.fetchone()
                connection.commit()
            if deleted:
                st.success(f"Pronostic #{deleted[0]} supprimé de l'historique.")
                st.rerun()
            else:
                st.warning("Ce pronostic n'existe déjà plus dans l'historique.")
        except Exception as error:
            st.error(f"Suppression impossible : {error}")


def render_upcoming_matches(registry):

    st.markdown("### 🔎 Retrouver une ancienne analyse")
    st.caption(
        "Saisis l'identifiant d'une prédiction pour consulter son instantané "
        "historique et, si le match n'a pas commencé, lancer une nouvelle analyse."
    )

    search_col, button_col = st.columns([3, 1])
    with search_col:
        prediction_id_input = st.number_input(
            "Identifiant de la prédiction",
            min_value=1,
            step=1,
            value=1,
            key="prediction_id_search",
        )
    with button_col:
        st.write("")
        st.write("")
        search_clicked = st.button(
            "Rechercher",
            key="search_prediction_by_id",
            use_container_width=True,
        )

    if search_clicked:
        try:
            st.session_state["prediction_lookup"] = load_prediction_for_reanalysis(
                int(prediction_id_input)
            )
            st.session_state.pop("reanalyzed_prediction", None)
        except Exception as error:
            st.session_state["prediction_lookup"] = None
            st.error(f"Recherche impossible : {error}")

    old_prediction = st.session_state.get("prediction_lookup")

    if old_prediction is not None:
        st.success(
            f"Prédiction #{old_prediction['id']} retrouvée : "
            f"{old_prediction['home_team']} - {old_prediction['away_team']}"
        )
        st.caption(
            f"Championnat : {old_prediction['competition']} | "
            f"Date du match : {old_prediction['match_date']} | "
            f"Analyse créée le : {old_prediction['created_at']}"
        )

        def _as_json_object(value):
            if isinstance(value, str):
                try:
                    return json.loads(value or "{}")
                except json.JSONDecodeError:
                    return {}
            return value or {}

        old_raw = _as_json_object(old_prediction["raw_probabilities_json"])
        old_calibrated = _as_json_object(
            old_prediction["calibrated_probabilities_json"]
        )
        old_odds = _as_json_object(old_prediction["bookmaker_odds_json"])

        with st.expander("📊 Consulter l'ancienne analyse", expanded=True):
            st.markdown("### ⚽ Buts attendus lors de cette analyse")
            goal_col1, goal_col2, goal_col3 = st.columns(3)
            goal_col1.metric(old_prediction["home_team"], f"{float(old_prediction['lambda_home']):.2f}")
            goal_col2.metric(old_prediction["away_team"], f"{float(old_prediction['lambda_away']):.2f}")
            goal_col3.metric("Total estimé", f"{float(old_prediction['lambda_home']) + float(old_prediction['lambda_away']):.2f}")

            labels_for_snapshot = {
                "over_1.5": "Plus de 1,5 but",
                "over_2.5": "Plus de 2,5 buts",
                "over_3.5": "Plus de 3,5 buts",
                "btts": "Les deux équipes marquent (BTTS)",
            }
            snapshot_values = {}
            for bookmaker, odds_by_market in old_odds.items():
                if isinstance(odds_by_market, dict):
                    snapshot_values[bookmaker] = calculate_value_bets(old_calibrated, odds_by_market)

            best_snapshot_value = {}
            for bookmaker_values in snapshot_values.values():
                for market, value in bookmaker_values.items():
                    current = best_snapshot_value.get(market)
                    if current is None or value["expected_value"] > current["expected_value"]:
                        best_snapshot_value[market] = value

            st.markdown("### 🎯 Probabilités enregistrées")
            for market, label in labels_for_snapshot.items():
                if market in old_calibrated:
                    render_market_card(market, label, float(old_calibrated[market]), best_snapshot_value.get(market))
            render_probability_legend()

            with st.expander("Comparer probabilités brutes et calibrées"):
                comparison_rows = []
                for market, label in labels_for_snapshot.items():
                    if market in old_raw or market in old_calibrated:
                        comparison_rows.append({
                            "Marché": label,
                            "Estimation brute": float(old_raw[market]) if market in old_raw else None,
                            "Estimation calibrée": float(old_calibrated[market]) if market in old_calibrated else None,
                        })
                if comparison_rows:
                    st.dataframe(pd.DataFrame(comparison_rows).style.format({"Estimation brute": "{:.1%}", "Estimation calibrée": "{:.1%}"}), use_container_width=True, hide_index=True)

            st.markdown("### 💶 Cotes Winamax / Betclic enregistrées")
            odds_rows = []
            for bookmaker, odds_by_market in old_odds.items():
                if isinstance(odds_by_market, dict):
                    for market, odds in odds_by_market.items():
                        if market in labels_for_snapshot:
                            value = snapshot_values.get(bookmaker, {}).get(market)
                            odds_rows.append({
                                "Bookmaker": bookmaker,
                                "Marché": labels_for_snapshot[market],
                                "Cote enregistrée": f"{float(odds):.2f}",
                                "EV théorique à l'époque": f"{value['expected_value']:+.1%}" if value else "—",
                            })
                elif bookmaker in labels_for_snapshot:
                    odds_rows.append({"Bookmaker": "Ancien format", "Marché": labels_for_snapshot[bookmaker], "Cote enregistrée": f"{float(odds_by_market):.2f}", "EV théorique à l'époque": "Non disponible"})
            if odds_rows:
                st.dataframe(pd.DataFrame(odds_rows), use_container_width=True, hide_index=True)
            else:
                st.info("Aucune cote bookmaker n'avait été enregistrée pour cette prédiction.")

            st.caption("Cet instantané conserve les buts attendus, les probabilités et les cotes saisies au moment du pronostic. Les statistiques détaillées par équipe n'étaient pas archivées dans l'ancien format.")
            if old_prediction["home_goals"] is not None and old_prediction["away_goals"] is not None:
                st.markdown(f"**Score réel :** {old_prediction['home_goals']} - {old_prediction['away_goals']}")

        with st.expander("📊 Statistiques historiques détaillées"):
            st.caption(
                "Les anciennes prédictions ne conservaient pas les diagnostics détaillés. "
                "Ces statistiques sont donc reconstruites à partir des résultats enregistrés "
                "avant la date de référence, avec le moteur actuel. Les probabilités affichées "
                "plus haut restent celles de l’instantané original."
            )
            if registry is None:
                st.warning("Les calibrateurs ne sont pas disponibles pour reconstruire les diagnostics.")
            else:
                try:
                    with postgres_connection() as connection:
                        reconstructed = predict_calibrated_match(
                            cursor=connection.cursor(),
                            home_team_id=int(old_prediction["home_team_id"]),
                            away_team_id=int(old_prediction["away_team_id"]),
                            competition=old_prediction["competition"],
                            as_of_date=old_prediction["as_of_date"],
                            registry=registry,
                        )
                    _render_team_statistics(reconstructed, old_prediction["home_team"], old_prediction["away_team"])
                    _render_data_coverage(reconstructed)
                except Exception as error:
                    st.warning(f"Diagnostics historiques indisponibles : {error}")
        match_date = pd.Timestamp(old_prediction["match_date"]).date()
        today = pd.Timestamp.now().date()
        match_finished = (
            old_prediction["home_goals"] is not None
            and old_prediction["away_goals"] is not None
        )
        status = (old_prediction["status"] or "").strip().lower()
        allowed_statuses = {"", "scheduled", "not started", "timed"}
        can_reanalyze = (
            not match_finished
            and match_date >= today
            and status in allowed_statuses
        )

        if match_finished:
            st.info(
                "Match terminé : l'ancienne analyse reste consultable, "
                "mais aucune nouvelle prédiction ne sera créée."
            )
        elif match_date < today:
            st.warning(
                "La date du match est passée : le recalcul est désactivé "
                "pour éviter d'utiliser des informations postérieures au match."
            )
        elif not can_reanalyze:
            st.warning(
                f"Statut du match « {old_prediction['status']} » : "
                "le recalcul n'est pas autorisé."
            )
        else:
            st.markdown("### 🔄 Nouvelle analyse")
            st.caption(
                "Le modèle et les données actuellement disponibles seront utilisés. "
                "Les anciennes cotes restent un instantané historique et ne seront "
                "pas reprises comme des cotes actuelles."
            )
            if st.button(
                "Nouvelle analyse avec le modèle actuel",
                key=f"reanalyze_prediction_{old_prediction['id']}",
                type="primary",
                use_container_width=True,
            ):
                if registry is None:
                    st.error("Les calibrateurs ne sont pas disponibles.")
                else:
                    try:
                        with st.spinner("Nouvelle analyse des données historiques..."):
                            with postgres_connection() as connection:
                                result = predict_calibrated_match(
                                    cursor=connection.cursor(),
                                    home_team_id=int(old_prediction["home_team_id"]),
                                    away_team_id=int(old_prediction["away_team_id"]),
                                    competition=old_prediction["competition"],
                                    as_of_date=old_prediction["match_date"],
                                    registry=registry,
                                )
                                new_prediction_id = save_prediction(
                                    connection=connection,
                                    match_id=int(old_prediction["match_id"]),
                                    competition=old_prediction["competition"],
                                    home_team=old_prediction["home_team"],
                                    away_team=old_prediction["away_team"],
                                    as_of_date=old_prediction["match_date"],
                                    result=result,
                                    bookmaker_odds={},
                                )

                        st.session_state["reanalyzed_prediction"] = {
                            "old_id": int(old_prediction["id"]),
                            "new_id": int(new_prediction_id),
                            "result": result,
                        }
                        st.success(
                            f"Nouvelle analyse enregistrée sous l'ID "
                            f"#{new_prediction_id}. L'ancienne prédiction "
                            f"#{old_prediction['id']} est conservée."
                        )
                    except Exception as error:
                        st.error(f"Recalcul impossible : {error}")

        reanalysis = st.session_state.get("reanalyzed_prediction")
        if reanalysis and reanalysis["old_id"] == int(old_prediction["id"]):
            new_result = reanalysis["result"]
            new_calibrated = new_result["calibrated_probabilities"]
            new_raw = new_result["raw_probabilities"]
            labels_for_comparison = {
                "over_1.5": "Over 1,5",
                "over_2.5": "Over 2,5",
                "over_3.5": "Over 3,5",
                "btts": "BTTS",
            }
            comparison_rows = []
            for market, label in labels_for_comparison.items():
                previous = old_calibrated.get(market)
                current = new_calibrated.get(market)
                comparison_rows.append({
                    "Marché": label,
                    "Ancienne probabilité": (
                        f"{float(previous):.1%}" if previous is not None else "—"
                    ),
                    "Nouvelle probabilité": f"{float(current):.1%}",
                    "Écart": (
                        f"{(float(current) - float(previous)) * 100:+.1f} pts"
                        if previous is not None else "—"
                    ),
                })
            st.markdown("### 📈 Comparaison ancienne / nouvelle analyse")
            st.caption(
                f"Ancien ID : #{reanalysis['old_id']} | "
                f"Nouvel ID : #{reanalysis['new_id']}"
            )
            st.dataframe(
                pd.DataFrame(comparison_rows),
                use_container_width=True,
                hide_index=True,
            )
            with st.expander("Détails de la nouvelle analyse"):
                st.write(
                    f"Buts attendus : {new_result['lambda_home']:.2f} - "
                    f"{new_result['lambda_away']:.2f}"
                )
                st.markdown("**Probabilités brutes**")
                st.json(new_raw)
                st.markdown("**Probabilités calibrées**")
                st.json(new_calibrated)

    elif "prediction_lookup" in st.session_state:
        st.error("Aucune prédiction trouvée avec cet identifiant.")

    st.markdown("## 📅 Les matchs à venir")
    st.caption(
        "Choisis une rencontre pour découvrir les scénarios de buts estimés par le modèle. "
        "Les explications sont simples au départ ; les détails restent disponibles au clic."
    )

    competitions = [
        "Tous", "Premier League", "Liga", "Serie A", "Bundesliga", "Ligue 1"
    ]
    selected_competition = st.selectbox("Championnat", competitions)
    matches = load_upcoming_matches(selected_competition)

    col1, col2 = st.columns(2)
    col1.metric("Matchs à venir enregistrés", len(matches))
    col2.metric(
        "Prochaine rencontre",
        matches.iloc[0]["match_date"].isoformat() if not matches.empty else "Non disponible",
    )

    st.caption(
        "Source gratuite : OpenFootball. Les calendriers peuvent être incomplets "
        "ou publiés tardivement selon les compétitions."
    )

    if matches.empty:
        st.info(
            "Aucun match à venir n'est actuellement présent dans la base. "
            "Depuis le PC qui héberge PostgreSQL local, lance "
            "`python scripts/sync_fixtures.py`, puis actualise cette page. "
            "Vérifie également la disponibilité des fichiers de saison OpenFootball."
        )
        _render_prediction_history()
        return

    
    st.markdown("### 🗓️ Calendrier")
    st.caption(
        "Clique sur une ligne pour sélectionner un match, puis sur "
        "« Analyser le match sélectionné ». Le tableau reste compact et défilant."
    )

    calendar_view = matches[
        ["match_date", "competition", "home_team", "away_team"]
    ].rename(
        columns={
            "match_date": "Date",
            "competition": "Championnat",
            "home_team": "Domicile",
            "away_team": "Extérieur",
        }
    )

    calendar_event = st.dataframe(
        calendar_view,
        use_container_width=True,
        hide_index=True,
        height=360,
        on_select="rerun",
        selection_mode="single-row",
        key="upcoming_matches_calendar",
    )

    selected_rows = calendar_event.selection.rows
    if selected_rows:
        selected_row = matches.iloc[selected_rows[0]]
        st.session_state["selected_calendar_match_id"] = int(selected_row["id"])

    selected_match_id = st.session_state.get("selected_calendar_match_id")
    selected_match = None

    if selected_match_id is not None:
        selected_matches = matches[matches["id"] == selected_match_id]
        if not selected_matches.empty:
            selected_match = selected_matches.iloc[0]
        else:
            st.session_state.pop("selected_calendar_match_id", None)

    if selected_match is not None:
        st.caption(
            f"Match sélectionné : **{selected_match['home_team']} – "
            f"{selected_match['away_team']}** · {selected_match['competition']}"
        )
    else:
        st.info("Sélectionne d'abord une ligne du calendrier.")

    if st.button(
        "🎯 Analyser le match sélectionné",
        type="primary",
        use_container_width=True,
        disabled=selected_match is None,
        key="analyze_selected_calendar_match",
    ):
        st.session_state["scroll_to_match_analysis"] = True

    st.markdown('<div id="match-analysis-anchor"></div>', unsafe_allow_html=True)
    st.markdown("### 🔬 Analyse du match sélectionné")

    if st.session_state.pop("scroll_to_match_analysis", False):
        components.html(
            """
            <script>
            const target = window.parent.document.getElementById("match-analysis-anchor");
            if (target) {
                target.scrollIntoView({ behavior: "smooth", block: "start" });
            }
            </script>
            """,
            height=0,
        )

    if selected_match is None:
        st.info("Sélectionne un match dans le tableau pour afficher les options d'analyse.")
        _render_prediction_history()
        return

    selected = selected_match

    st.markdown("#### 💶 Cotes bookmakers (facultatif)")
    st.caption(
        "Saisis les cotes décimales disponibles chez Winamax et Betclic. "
        "Laisse 0,00 lorsqu'une cote n'est pas disponible. "
        "Aucune cote n'est récupérée automatiquement."
    )
    market_labels = {
        "over_1.5": "Over 1,5 buts",
        "over_2.5": "Over 2,5 buts",
        "over_3.5": "Over 3,5 buts",
        "btts": "BTTS — Oui",
    }
    bookmaker_odds = {}
    bookmaker_columns = st.columns(2)
    for bookmaker, column in zip(("Winamax", "Betclic"), bookmaker_columns):
        with column:
            st.markdown(f"**{bookmaker}**")
            bookmaker_odds[bookmaker] = {}
            for market, label in market_labels.items():
                bookmaker_odds[bookmaker][market] = st.number_input(
                    f"{label}",
                    min_value=0.0,
                    max_value=1000.0,
                    value=0.0,
                    step=0.05,
                    format="%.2f",
                    key=f"odds_{bookmaker.lower()}_{selected.id}_{market}",
                )

    if st.button("Calculer les probabilités", type="primary", use_container_width=True):
        if registry is None:
            st.error("Les calibrateurs ne sont pas disponibles.")
            return

        try:
            with st.spinner("Analyse des données historiques..."):
                with postgres_connection() as connection:
                    result = predict_calibrated_match(
                        cursor=connection.cursor(),
                        home_team_id=int(selected.home_team_id),
                        away_team_id=int(selected.away_team_id),
                        competition=selected.competition,
                        as_of_date=selected.match_date,
                        registry=registry,
                    )
                    prediction_id = save_prediction(
                        connection=connection,
                        match_id=int(selected.id),
                        competition=selected.competition,
                        home_team=selected.home_team,
                        away_team=selected.away_team,
                        as_of_date=selected.match_date,
                        result=result,
                        bookmaker_odds=bookmaker_odds,
                    )

            st.success("Analyse enregistrée dans ton historique.")
            st.markdown(f"## {selected.home_team}  **VS**  {selected.away_team}")
            st.caption(
                f"{result['competition']} · Historique arrêté au {result['as_of_date']}"
            )

            st.markdown("### ⚽ Les buts attendus")
            c1, c2, c3 = st.columns(3)
            c1.metric(selected.home_team, f"{result['lambda_home']:.2f}")
            c2.metric(selected.away_team, f"{result['lambda_away']:.2f}")
            c3.metric("Total estimé", f"{result['total_expected_goals']:.2f}")
            with st.expander("Que signifient les buts attendus ?"):
                st.write(
                    "C'est une moyenne statistique calculée à partir des résultats passés. "
                    "Ce n'est pas le score exact annoncé pour le match."
                )

            with st.expander("Voir les statistiques des équipes"):
                _render_team_statistics(result, selected.home_team, selected.away_team)
                _render_data_coverage(result)

            st.markdown("---")
            st.markdown("### 🏆 Résultat du match (1N2)")
            st.caption(
                "Probabilités brutes issues du modèle de Poisson : victoire à domicile, "
                "match nul ou victoire à l'extérieur."
            )
            outcome = result["match_outcome_probabilities"]
            outcome_columns = st.columns(3)
            outcome_columns[0].metric(
                f"Victoire {selected.home_team}",
                f"{outcome['home_win']:.1%}",
            )
            outcome_columns[1].metric("Match nul", f"{outcome['draw']:.1%}")
            outcome_columns[2].metric(
                f"Victoire {selected.away_team}",
                f"{outcome['away_win']:.1%}",
            )

            with st.expander("Voir les 5 scores exacts les plus probables"):
                score_rows = [
                    {
                        "Score": f"{home_goals} - {away_goals}",
                        "Probabilité": probability,
                    }
                    for home_goals, away_goals, probability in result["top_scores"]
                ]
                score_frame = pd.DataFrame(score_rows)
                st.dataframe(
                    score_frame.style.format({"Probabilité": "{:.1%}"}),
                    use_container_width=True,
                    hide_index=True,
                )
                st.caption(
                    "Les scores sont des scénarios classés par probabilité, "
                    "pas des résultats annoncés."
                )

            st.markdown("---")
            st.markdown("### 🎯 Les pronostics expliqués")
            st.caption(
                "Le pourcentage représente une probabilité estimée. "
                "Une estimation élevée n'est jamais une certitude."
            )
            labels = {
                "over_1.5": "Plus de 1,5 but",
                "over_2.5": "Plus de 2,5 buts",
                "over_3.5": "Plus de 3,5 buts",
                "btts": "Les deux équipes marquent (BTTS)",
            }
            bookmaker_value_results = {
                bookmaker: calculate_value_bets(
                    result["calibrated_probabilities"],
                    odds_by_market,
                )
                for bookmaker, odds_by_market in bookmaker_odds.items()
            }

            # Meilleure opportunité disponible pour chaque marché
            best_value_by_market = {}
            for bookmaker, market_results in bookmaker_value_results.items():
                for market, value in market_results.items():
                    current = best_value_by_market.get(market)
                    if current is None or value["expected_value"] > current["expected_value"]:
                        best_value_by_market[market] = value

            # Présentation visuelle des probabilités
            for market, label in labels.items():
                render_market_card(
                    market,
                    label,
                    result["calibrated_probabilities"][market],
                    best_value_by_market.get(market),
                )

            render_probability_legend()

            with st.expander("Comparer toutes les estimations"):
                rows = []
                for market, label in labels.items():
                    rows.append({
                        "Marché": label,
                        "Estimation brute": result["raw_probabilities"][market],
                        "Estimation calibrée": result["calibrated_probabilities"][market],
                    })

                comparison = pd.DataFrame(rows)
                st.dataframe(
                    comparison.style.format({
                        "Estimation brute": "{:.1%}",
                        "Estimation calibrée": "{:.1%}",
                    }),
                    use_container_width=True,
                    hide_index=True,
                )

            # Comparaison des bookmakers
            st.markdown("---")
            st.subheader("💎 Comparaison Winamax / Betclic")

            value_rows = []
            for bookmaker, market_results in bookmaker_value_results.items():
                for market, value in market_results.items():
                    value_rows.append({
                        "Bookmaker": bookmaker,
                        "Marché": labels[market],
                        "Cote proposée": f"{value['bookmaker_odds']:.2f}",
                        "Cote juste modèle": f"{value['fair_odds']:.2f}",
                        "Probabilité implicite": f"{value['implied_probability']:.1%}",
                        "Écart modèle / cote": f"{value['probability_edge'] * 100:+.1f} pts",
                        "EV théorique": f"{value['expected_value'] * 100:+.1f}%",
                        "Indicateur": value["value_label"],
                    })

            if value_rows:
                value_frame = pd.DataFrame(value_rows)
                st.dataframe(
                    value_frame,
                    use_container_width=True,
                    hide_index=True,
                )

                best_rows = (
                    value_frame.assign(
                        _odds=value_frame["Cote proposée"].astype(float)
                    )
                    .sort_values("_odds", ascending=False)
                    .drop_duplicates("Marché")
                )

                st.markdown("**Meilleure cote saisie par marché**")
                st.dataframe(
                    best_rows[
                        ["Marché", "Bookmaker", "Cote proposée", "EV théorique"]
                    ],
                    use_container_width=True,
                    hide_index=True,
                )

                st.caption(
                    "EV = probabilité calibrée × cote − 1, avant prise en compte "
                    "de la marge globale du bookmaker et de l'incertitude du modèle. "
                    "Les seuils sont des repères internes, pas une garantie."
                )
            else:
                st.info(
                    "Saisis au moins une cote supérieure à 1,00 chez Winamax ou Betclic."
                )
            st.warning(
                "La valeur attendue dépend de la justesse des probabilités du modèle. "
                "Les cotes saisies ne sont pas vérifiées automatiquement et la marge du bookmaker "
                "n'est pas retirée. Aucun résultat n'est garanti."
            )
        except Exception as error:
            st.warning(f"Analyse indisponible pour ce match : {error}")

    _render_prediction_history()
