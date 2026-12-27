"""Performance dashboard based only on stored forecasts and settled scores."""
import json

import pandas as pd
import streamlit as st

from src.database.postgres import postgres_connection
from src.statistics.performance_metrics import MARKETS, calculate_market_metrics
from src.statistics.prediction_history import settle_finished_predictions


MARKET_LABELS = {
    "over_1.5": "Over 1.5",
    "over_2.5": "Over 2.5",
    "over_3.5": "Over 3.5",
    "btts": "BTTS",
}


def _json_object(value):
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, dict) else {}
        except (TypeError, ValueError):
            return {}
    return {}


def load_performance_data():
    """Settle newly finished fixtures and return real prediction snapshots."""
    with postgres_connection() as connection:
        newly_settled = settle_finished_predictions(connection)
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    p.id, p.created_at, p.competition, p.home_team, p.away_team,
                    p.as_of_date, p.raw_probabilities_json,
                    p.calibrated_probabilities_json, p.actual_home_goals,
                    p.actual_away_goals, p.outcomes_json, p.settled_at
                FROM public.prediction_history AS p
                WHERE p.settled_at IS NOT NULL
                ORDER BY p.created_at DESC, p.id DESC
                """
            )
            settled_rows = cursor.fetchall()
            cursor.execute(
                """
                SELECT COUNT(*)
                FROM public.prediction_history
                WHERE settled_at IS NULL
                """
            )
            pending_count = cursor.fetchone()[0]

    columns = [
        "id", "created_at", "competition", "home_team", "away_team",
        "as_of_date", "raw_probabilities_json",
        "calibrated_probabilities_json", "actual_home_goals",
        "actual_away_goals", "outcomes_json", "settled_at",
    ]
    return pd.DataFrame(settled_rows, columns=columns), int(pending_count), int(newly_settled)


def _format_metric(value, digits=3):
    return "—" if value is None else f"{value:.{digits}f}"


def render_performance_page():
    st.markdown('<div class="eyebrow">SUIVI DU MODÈLE</div>', unsafe_allow_html=True)
    st.title("Performances réelles")
    st.caption(
        "Chaque indicateur compare une prédiction enregistrée avant le match "
        "au score final réellement stocké dans la base."
    )

    try:
        predictions, pending_count, newly_settled = load_performance_data()
    except Exception as error:
        st.error(f"Impossible de charger les performances : {error}")
        return

    if newly_settled:
        st.success(f"{newly_settled} prédiction(s) rapprochée(s) des scores finaux.")

    total_count = len(predictions) + pending_count
    first, second, third = st.columns(3)
    first.metric("Prédictions enregistrées", total_count)
    second.metric("Résultats vérifiés", len(predictions))
    third.metric("En attente du score final", pending_count)

    if predictions.empty:
        st.info(
            "Aucune prédiction n'a encore de résultat final associé. "
            "Les indicateurs apparaîtront automatiquement après les prochains matchs analysés et terminés."
        )
        return

    competitions = ["Tous"] + sorted(
        predictions["competition"].dropna().astype(str).unique().tolist()
    )
    selected_competition = st.selectbox(
        "Filtrer par championnat",
        competitions,
        key="performance_competition",
    )
    filtered = (
        predictions if selected_competition == "Tous"
        else predictions[predictions["competition"] == selected_competition]
    )
    records = filtered.to_dict("records")

    st.markdown("### Qualité des prédictions par marché")
    st.caption(
        "Taux de réussite : probabilité annoncée ≥ 50 % considérée comme un pronostic positif. "
        "Brier et LogLoss évaluent la qualité des probabilités ; plus ils sont bas, mieux c'est."
    )
    metric_rows = []
    for market in MARKETS:
        metrics = calculate_market_metrics(records, market)
        metric_rows.append({
            "Marché": MARKET_LABELS[market],
            "Évaluations": metrics["count"],
            "Réussites": (
                f"{metrics['hit_rate']:.1%}" if metrics["hit_rate"] is not None else "—"
            ),
            "Brier Score": _format_metric(metrics["brier"]),
            "LogLoss": _format_metric(metrics["log_loss"]),
        })
    st.dataframe(
        pd.DataFrame(metric_rows),
        use_container_width=True,
        hide_index=True,
    )

    st.markdown("### Historique des prédictions vérifiées")
    display_rows = []
    for record in records[:250]:
        probabilities = _json_object(record["calibrated_probabilities_json"])
        if not probabilities:
            probabilities = _json_object(record["raw_probabilities_json"])
        outcomes = _json_object(record["outcomes_json"])
        markets = []
        for market in MARKETS:
            probability = probabilities.get(market)
            outcome = outcomes.get(market)
            if probability is not None and outcome is not None:
                markets.append(
                    f"{MARKET_LABELS[market]} {float(probability):.0%} "
                    f"({'OK' if int(outcome) else 'KO'})"
                )
        score = f"{record['actual_home_goals']}–{record['actual_away_goals']}"
        display_rows.append({
            "Date prédiction": record["created_at"],
            "Championnat": record["competition"],
            "Match": f"{record['home_team']} – {record['away_team']}",
            "Score réel": score,
            "Probabilités / résultat": " · ".join(markets),
        })
    st.dataframe(
        pd.DataFrame(display_rows),
        use_container_width=True,
        hide_index=True,
    )
    if len(filtered) > 250:
        st.caption("Affichage limité aux 250 prédictions vérifiées les plus récentes.")

    st.caption(
        "Les prédictions historiques ne sont pas recalculées. "
        "Les scores sont pris uniquement sur les matchs marqués comme terminés."
    )
