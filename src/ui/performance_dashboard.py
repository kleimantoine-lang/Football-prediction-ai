"""Single-page manual performance dashboard for goal-market predictions."""
import json

import pandas as pd
import streamlit as st

from src.database.postgres import postgres_connection
from src.statistics.prediction_performance import (
    MARKET_LABELS,
    MARKET_THRESHOLDS,
    TRACKING_START_DATE,
    calculate_market_outcomes,
    correct_manual_score,
    ensure_performance_schema,
    record_manual_score,
)


def _json_object(value):
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            return json.loads(value or "{}")
        except json.JSONDecodeError:
            return {}
    return {}


def _load_predictions():
    with postgres_connection() as connection:
        ensure_performance_schema(connection)
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    p.id, p.match_id, p.created_at, p.as_of_date, p.competition,
                    p.home_team, p.away_team, p.lambda_home, p.lambda_away,
                    p.raw_probabilities_json, p.calibrated_probabilities_json,
                    m.match_date, m.status, m.home_goals, m.away_goals,
                    r.actual_home_goals, r.actual_away_goals,
                    r.outcomes_json, r.thresholds_json, r.recorded_at,
                    r.updated_at
                FROM public.prediction_history AS p
                JOIN public.matches AS m ON m.id = p.match_id
                LEFT JOIN public.prediction_performance_results AS r
                    ON r.prediction_id = p.id
                WHERE p.created_at >= %s::date
                ORDER BY p.created_at DESC, p.id DESC
                """,
                (TRACKING_START_DATE,),
            )
            rows = cursor.fetchall()
            columns = [item.name for item in cursor.description]
    data = pd.DataFrame(rows, columns=columns)
    if data.empty:
        return data
    # Keep one reference snapshot per match: the latest analysis wins.
    # Prefer an already-recorded result when legacy duplicate snapshots exist;
    # otherwise use the latest analysis. This avoids hiding scores entered earlier.
    data["_has_recorded_result"] = data["recorded_at"].notna()
    return (
        data.sort_values(
            ["_has_recorded_result", "created_at", "id"],
            ascending=[False, False, False],
        )
        .drop_duplicates(subset=["match_id"], keep="first")
        .drop(columns=["_has_recorded_result"])
        .reset_index(drop=True)
    )


def _prepare_recorded_data(predictions):
    rows = []
    recorded = predictions[predictions["recorded_at"].notna()]
    for record in recorded.to_dict("records"):
        probabilities = _json_object(record["calibrated_probabilities_json"])
        outcomes = _json_object(record["outcomes_json"])
        thresholds = _json_object(record["thresholds_json"])
        score_home = int(record["actual_home_goals"])
        score_away = int(record["actual_away_goals"])
        for market, label in MARKET_LABELS.items():
            if market not in probabilities:
                continue
            threshold = float(thresholds.get(market, MARKET_THRESHOLDS[market]))
            probability = float(probabilities[market])
            rows.append({
                "prediction_id": int(record["id"]),
                "created_at": record["created_at"],
                "date": record["recorded_at"],
                "month": pd.Timestamp(record["recorded_at"]).strftime("%Y-%m"),
                "competition": record["competition"],
                "match": f"{record['home_team']} — {record['away_team']}",
                "market": market,
                "market_label": label,
                "probability": probability,
                "threshold": threshold,
                "selected": probability >= threshold,
                "outcome": int(outcomes.get(market, 0)),
                "score": f"{score_home}-{score_away}",
            })
    return pd.DataFrame(rows)


def _filter_recorded(records, period, competition, market):
    if records.empty:
        return records
    data = records.copy()
    now = pd.Timestamp.now(tz="UTC")
    if period != "Tout":
        if period == "Année en cours":
            start = pd.Timestamp(year=now.year, month=1, day=1, tz="UTC")
        else:
            day_windows = {
                "7 derniers jours": 7,
                "30 derniers jours": 30,
                "90 derniers jours": 90,
            }
            start = now - pd.Timedelta(days=day_windows[period])
        created = pd.to_datetime(data["created_at"], utc=True)
        data = data.loc[created >= start]
    if competition != "Toutes":
        data = data[data["competition"] == competition]
    if market != "Tous":
        # The selectbox displays a human-readable label; the dataframe stores
        # the stable market key (for example, "over_1.5").
        market_key = next(
            (key for key, label in MARKET_LABELS.items() if label == market),
            None,
        )
        if market_key is None:
            return data.iloc[0:0]
        data = data[data["market"] == market_key]
    return data


def _render_score_entry(pending):
    st.markdown("### Saisir les scores des matchs terminés")
    st.caption(
        "Une seule analyse de référence (la plus récente) est conservée par match. "
        "Les anciennes analyses restent en base mais ne sont pas recomptées."
    )
    if pending.empty:
        st.info("Aucun match terminé ne reste à compléter.")
        return

    options = {
        (
            f"#{row.id} · {row.competition} · "
            f"{row.home_team} — {row.away_team} · "
            f"{pd.Timestamp(row.match_date).strftime('%d/%m/%Y')}"
        ): int(row.id)
        for row in pending.itertuples()
    }
    selected_label = st.selectbox(
        "Match à compléter",
        list(options.keys()),
        key="performance_pending_match",
    )
    selected_id = options[selected_label]
    selected = pending.loc[pending["id"] == selected_id].iloc[0]
    probabilities = _json_object(selected["calibrated_probabilities_json"])
    if pd.notna(selected["home_goals"]) and pd.notna(selected["away_goals"]):
        st.info(
            f"Score actuellement présent dans la base : "
            f"{int(selected['home_goals'])}-{int(selected['away_goals'])}. "
            "Vérifie-le ou corrige-le avant validation."
        )
    else:
        st.info(
            "Aucun score n'est disponible dans la base. "
            "Saisis le score final vérifié ci-dessous."
        )
    preview_rows = []
    for market, label in MARKET_LABELS.items():
        if market not in probabilities:
            continue
        probability = float(probabilities[market])
        threshold = MARKET_THRESHOLDS[market]
        preview_rows.append({
            "Marché": label,
            "Probabilité IA": f"{probability:.1%}",
            "Seuil": f"{threshold:.0%}",
            "Retenu": "Oui" if probability >= threshold else "Non",
        })
    st.dataframe(pd.DataFrame(preview_rows), use_container_width=True, hide_index=True)

    with st.form(f"score_entry_{selected_id}"):
        score_home_col, score_away_col = st.columns(2)
        with score_home_col:
            home_goals = st.number_input(
                selected["home_team"], min_value=0, max_value=30, step=1,
                value=int(selected["home_goals"]) if pd.notna(selected["home_goals"]) else 0,
                key=f"entry_home_{selected_id}",
            )
        with score_away_col:
            away_goals = st.number_input(
                selected["away_team"], min_value=0, max_value=30, step=1,
                value=int(selected["away_goals"]) if pd.notna(selected["away_goals"]) else 0,
                key=f"entry_away_{selected_id}",
            )
        submitted = st.form_submit_button(
            "Valider le score final", type="primary", use_container_width=True
        )
    if submitted:
        try:
            with postgres_connection() as connection:
                record_manual_score(
                    connection, selected_id, int(home_goals), int(away_goals)
                )
            st.success(
                f"Score {int(home_goals)}-{int(away_goals)} enregistré. "
                "Le match a été ajouté aux performances."
            )
            st.rerun()
        except Exception as error:
            st.error(f"Enregistrement impossible : {error}")


def _render_correction(record):
    prediction_id = int(record["id"])
    current_home = int(record["actual_home_goals"])
    current_away = int(record["actual_away_goals"])
    with st.expander("Corriger le score enregistré"):
        st.caption(
            "L'ancienne valeur sera conservée dans l'historique des corrections."
        )
        with st.form(f"correct_score_{prediction_id}"):
            col_home, col_away = st.columns(2)
            with col_home:
                home = st.number_input(
                    record["home_team"], min_value=0, max_value=30,
                    value=current_home, step=1, key=f"correct_home_{prediction_id}",
                )
            with col_away:
                away = st.number_input(
                    record["away_team"], min_value=0, max_value=30,
                    value=current_away, step=1, key=f"correct_away_{prediction_id}",
                )
            submitted = st.form_submit_button("Enregistrer la correction")
        if submitted:
            try:
                with postgres_connection() as connection:
                    correct_manual_score(connection, prediction_id, int(home), int(away))
                st.success("Score corrigé et statistiques recalculées.")
                st.rerun()
            except Exception as error:
                st.error(f"Correction impossible : {error}")
        with postgres_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT previous_home_goals, previous_away_goals,
                           new_home_goals, new_away_goals, corrected_at
                    FROM public.prediction_performance_corrections
                    WHERE prediction_id = %s
                    ORDER BY corrected_at DESC
                    """,
                    (prediction_id,),
                )
                corrections = cursor.fetchall()
        if corrections:
            history = pd.DataFrame(
                [
                    {
                        "Ancien score": f"{row[0]}-{row[1]}",
                        "Nouveau score": f"{row[2]}-{row[3]}",
                        "Corrigé le": row[4],
                    }
                    for row in corrections
                ]
            )
            st.dataframe(history, use_container_width=True, hide_index=True)
        else:
            st.caption("Aucune correction enregistrée.")


def render_prediction_performance():
    """Render the new manual, threshold-based goal-market performance page."""
    st.header("📈 Performance des prédictions")
    st.caption(
        f"Nouveau suivi ouvert le {pd.Timestamp(TRACKING_START_DATE).strftime('%d/%m/%Y')}. "
        "Seuls les marchés dépassant leur seuil sont comptabilisés."
    )

    try:
        predictions = _load_predictions()
    except Exception as error:
        st.error(f"Impossible de charger les performances : {error}")
        return

    pending = predictions[
        predictions["recorded_at"].isna()
        & (pd.to_datetime(predictions["match_date"]).dt.date < pd.Timestamp.now().date())
    ].copy()

    st.markdown("---")
    _render_score_entry(pending)

    recorded_predictions = predictions[predictions["recorded_at"].notna()].copy()
    market_options = ["Tous", *MARKET_LABELS.values()]
    competition_options = ["Toutes"] + sorted(
        value for value in predictions["competition"].dropna().unique().tolist()
    )
    filter_columns = st.columns(3)
    with filter_columns[0]:
        period = st.selectbox(
            "Période", ["Tout", "7 derniers jours", "30 derniers jours",
                        "90 derniers jours", "Année en cours"],
            index=0, key="performance_period",
        )
    with filter_columns[1]:
        competition = st.selectbox(
            "Championnat", competition_options, key="performance_competition"
        )
    with filter_columns[2]:
        market = st.selectbox(
            "Marché", market_options, key="performance_market"
        )

    records = _prepare_recorded_data(recorded_predictions)
    filtered = _filter_recorded(records, period, competition, market)
    selected = filtered[filtered["selected"]] if not filtered.empty else filtered

    st.markdown("---")
    st.subheader("Vue d'ensemble")
    matches_count = int(filtered["prediction_id"].nunique()) if not filtered.empty else 0
    global_count = len(filtered)
    global_wins = int(filtered["outcome"].sum()) if global_count else 0
    global_rate = global_wins / global_count if global_count else None
    selections_count = len(selected)
    selected_wins = int(selected["outcome"].sum()) if selections_count else 0
    selected_rate = selected_wins / selections_count if selections_count else None
    metrics = st.columns(4)
    metrics[0].metric("Matchs enregistrés", matches_count)
    metrics[1].metric(
        "Réussite globale du modèle",
        f"{global_rate:.1%}" if global_rate is not None else "—",
        help="Tous les marchés des analyses de référence, y compris ceux sous les seuils.",
    )
    metrics[2].metric("Sélections retenues", selections_count)
    metrics[3].metric(
        "Réussite des sélections",
        f"{selected_rate:.1%}" if selected_rate is not None else "—",
        help="Uniquement les marchés dont la probabilité atteint leur seuil.",
    )
    st.caption(
        "Performance globale = tous les marchés évalués. Performance des sélections = "
        "uniquement les marchés dépassant leur seuil. Une seule analyse par match."
    )

    st.markdown("---")
    st.subheader("Résultats par marché")
    market_rows = []
    for market_key, label in MARKET_LABELS.items():
        all_market = filtered[filtered["market"] == market_key] if not filtered.empty else filtered
        subset = selected[selected["market"] == market_key] if not selected.empty else selected
        count = len(subset)
        market_rows.append({
            "Marché": label,
            "Seuil": f"{MARKET_THRESHOLDS[market_key]:.0%}",
            "Matchs évalués": len(all_market),
            "Réussite globale": f"{all_market['outcome'].mean():.1%}" if len(all_market) else "—",
            "Sélections": count,
            "Réussite des sélections": f"{subset['outcome'].mean():.1%}" if count else "—",
        })
    st.dataframe(pd.DataFrame(market_rows), use_container_width=True, hide_index=True)

    # Visualisation lisible : réussite / nombre total de matchs par marché.
    st.markdown("---")
    st.subheader("Taux de réussite par marché")
    st.caption(
        "Comparaison du taux de réussite global et du taux de réussite des seules "
        "sélections retenues, avec les volumes gagnés / évalués."
    )

    market_order = list(MARKET_LABELS.keys())
    chart_columns = st.columns(2)
    for index, market_key in enumerate(market_order):
        label = MARKET_LABELS[market_key]
        all_market = filtered[filtered["market"] == market_key] if not filtered.empty else filtered
        subset = selected[selected["market"] == market_key] if not selected.empty else selected
        total = len(all_market)
        wins_market = int(all_market["outcome"].sum()) if total else 0
        selected_total = len(subset)
        selected_wins_market = int(subset["outcome"].sum()) if selected_total else 0
        with chart_columns[index % 2]:
            st.markdown(f"**{label}**")
            if total:
                st.progress(
                    wins_market / total,
                    text=f"Global : {wins_market}/{total} · {wins_market / total:.1%}",
                )
            else:
                st.progress(0.0, text="Global : aucune donnée")
            if selected_total:
                st.caption(
                    f"Sélections : {selected_wins_market}/{selected_total} · "
                    f"{selected_wins_market / selected_total:.1%}"
                )
            else:
                st.caption("Sélections : aucune prédiction au-dessus du seuil")

    if not selected.empty:
        monthly = (
            selected.groupby(["month", "market_label"], as_index=False)
            .agg(selections=("outcome", "size"), success_rate=("outcome", "mean"))
        )
        if monthly["month"].nunique() > 1:
            chart = monthly.pivot(
                index="month", columns="market_label", values="success_rate"
            )
            st.subheader("Évolution mensuelle")
            st.line_chart(chart, y_label="Taux de réussite", x_label="Mois")

    st.markdown("---")
    st.subheader("Historique des matchs enregistrés")
    st.caption(
        "Les probabilités affichées sont celles sauvegardées au moment de l'analyse, "
        "pas des probabilités recalculées après le match."
    )
    if recorded_predictions.empty:
        st.info("Les matchs apparaîtront ici après la première saisie de score.")
        return

    visible_ids = set(filtered["prediction_id"].unique()) if not filtered.empty else set()
    history = recorded_predictions[
        recorded_predictions["id"].isin(visible_ids)
    ].sort_values("created_at", ascending=False)
    if history.empty:
        st.info("Aucun match ne correspond aux filtres sélectionnés.")
        return

    search = st.text_input(
        "Rechercher une équipe ou un championnat", key="performance_history_search"
    ).strip().casefold()
    if search:
        mask = (
            history["home_team"].str.casefold().str.contains(search, na=False)
            | history["away_team"].str.casefold().str.contains(search, na=False)
            | history["competition"].str.casefold().str.contains(search, na=False)
        )
        history = history[mask]

    history_rows = []
    for row in history.to_dict("records"):
        history_rows.append({
            "Date du pronostic": row["created_at"],
            "Championnat": row["competition"],
            "Match": f"{row['home_team']} — {row['away_team']}",
            "Score final": f"{row['actual_home_goals']}-{row['actual_away_goals']}",
            "ID": int(row["id"]),
        })
    st.dataframe(pd.DataFrame(history_rows), use_container_width=True, hide_index=True)

    for row in history.to_dict("records"):
        prediction_id = int(row["id"])
        score = f"{row['actual_home_goals']}-{row['actual_away_goals']}"
        match_label = f"#{prediction_id} · {row['home_team']} — {row['away_team']} · {score}"
        with st.expander(match_label):
            probabilities = _json_object(row["calibrated_probabilities_json"])
            raw_probabilities = _json_object(row["raw_probabilities_json"])
            outcomes = calculate_market_outcomes(
                row["actual_home_goals"], row["actual_away_goals"]
            )
            detail_rows = []
            thresholds = _json_object(row.get("thresholds_json"))
            for market_key, label in MARKET_LABELS.items():
                probability = probabilities.get(market_key)
                if probability is None:
                    continue
                threshold = float(thresholds.get(market_key, MARKET_THRESHOLDS[market_key]))
                is_selected = float(probability) >= threshold
                detail_rows.append({
                    "Marché": label,
                    "Probabilité IA initiale": f"{float(probability):.1%}",
                    "Seuil appliqué": f"{threshold:.0%}",
                    "Sélection retenue": "Oui" if is_selected else "Non",
                    "Résultat réel": "Gagné" if outcomes[market_key] else "Perdu",
                })
            st.write(
                f"Analyse créée le : {row['created_at']} · "
                f"Score final : {score}"
            )
            st.write(
                f"Buts attendus à l'analyse : {float(row['lambda_home']):.2f} "
                f"pour {row['home_team']} · {float(row['lambda_away']):.2f} "
                f"pour {row['away_team']}"
            )
            if raw_probabilities:
                raw_rows = [
                    {
                        "Marché": MARKET_LABELS.get(key, key),
                        "Probabilité brute du modèle": f"{float(value):.1%}",
                        "Probabilité calibrée enregistrée": (
                            f"{float(probabilities[key]):.1%}" if key in probabilities else "—"
                        ),
                    }
                    for key, value in raw_probabilities.items()
                ]
                st.dataframe(
                    pd.DataFrame(raw_rows),
                    use_container_width=True,
                    hide_index=True,
                )
            st.dataframe(pd.DataFrame(detail_rows), use_container_width=True, hide_index=True)
            _render_correction(row)
