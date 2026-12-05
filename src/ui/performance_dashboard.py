"""Performance dashboard based on predictions settled in Supabase."""
import json
from src.database.postgres import postgres_connection

import pandas as pd
import streamlit as st

from src.statistics.prediction_history import ensure_prediction_history_schema


MARKET_LABELS = {
    "over_1.5": "Over 1,5",
    "over_2.5": "Over 2,5",
    "over_3.5": "Over 3,5",
    "btts": "BTTS Oui",
}


def _load_settled_predictions(db_path):
    with postgres_connection() as connection:
        ensure_prediction_history_schema(connection)
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT id, created_at, settled_at, competition, home_team, away_team,
                       calibrated_probabilities_json, outcomes_json, profit_units_json
                FROM public.prediction_history
                WHERE settled_at IS NOT NULL
                ORDER BY settled_at
                """
            )
            rows = cursor.fetchall()
            columns = [column.name for column in cursor.description]
        return pd.DataFrame(rows, columns=columns)


def _expand_market_rows(predictions):
    rows = []
    for record in predictions.to_dict("records"):
        probabilities = json.loads(record["calibrated_probabilities_json"] or "{}")
        outcomes = json.loads(record["outcomes_json"] or "{}")
        profits = json.loads(record["profit_units_json"] or "{}")
        for market, label in MARKET_LABELS.items():
            if market not in probabilities or market not in outcomes:
                continue
            probability = float(probabilities[market])
            outcome = int(outcomes[market])
            rows.append({
                "prediction_id": record["id"],
                "date": record["settled_at"],
                "month": str(record["settled_at"])[:7],
                "competition": record["competition"],
                "market": market,
                "market_label": label,
                "probability": probability,
                "outcome": outcome,
                "brier": (probability - outcome) ** 2,
                "profit": (
                    float(profits[market])
                    if market in profits and not isinstance(profits[market], dict)
                    else None
                ),
                "profit_winamax": (
                    float(profits["Winamax"][market])
                    if isinstance(profits.get("Winamax"), dict)
                    and market in profits["Winamax"] else None
                ),
                "profit_betclic": (
                    float(profits["Betclic"][market])
                    if isinstance(profits.get("Betclic"), dict)
                    and market in profits["Betclic"] else None
                ),
                "profit_count": sum((
                    market in profits.get("Winamax", {}),
                    market in profits.get("Betclic", {}),
                    market in profits and not isinstance(profits[market], dict),
                )),
                "profit_sum": sum(
                    float(profits[bookmaker][market])
                    for bookmaker in ("Winamax", "Betclic")
                    if isinstance(profits.get(bookmaker), dict)
                    and market in profits[bookmaker]
                ) + (
                    float(profits[market])
                    if market in profits and not isinstance(profits[market], dict)
                    else 0.0
                ),
            })
    return pd.DataFrame(rows)


def render_prediction_performance(db_path):
    """Render observed hit rates, calibration, ROI and performance breakdowns."""
    st.header("📈 Performances réelles des pronostics")
    st.caption(
        "Uniquement les pronostics enregistrés avant match et dont le score final "
        "a été récupéré. Les analyses non réglées ne sont pas incluses."
    )

    predictions = _load_settled_predictions(db_path)
    if predictions.empty:
        st.info(
            "Aucun pronostic réglé pour le moment. Les indicateurs apparaîtront "
            "après récupération des premiers scores finaux."
        )
        return

    data = _expand_market_rows(predictions)
    if data.empty:
        st.warning("Les pronostics réglés ne contiennent pas de données de marché exploitables.")
        return

    total_predictions = int(predictions["id"].nunique())
    total_market_forecasts = len(data)
    overall_hit_rate = data["outcome"].mean()
    overall_brier = data["brier"].mean()
    priced = data[data["profit_count"] > 0]
    total_profit = priced["profit_sum"].sum() if not priced.empty else None
    total_bets = int(priced["profit_count"].sum()) if not priced.empty else 0
    total_roi = total_profit / total_bets if total_bets else None

    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Pronostics réglés", total_predictions)
    c2.metric("Prévisions de marché", total_market_forecasts)
    c3.metric("Réussite moyenne", f"{overall_hit_rate:.1%}")
    c4.metric("Brier score moyen", f"{overall_brier:.3f}")
    c5.metric("ROI global", f"{total_roi:.1%}" if total_roi is not None else "—")
    st.caption(
        "Le Brier score mesure l'erreur probabiliste (plus bas est meilleur). "
        "Le ROI est calculé uniquement sur les marchés avec cote saisie, à mise fixe "
        "d'une unité par pari. La réussite moyenne agrège les marchés disponibles."
    )

    st.markdown("---")
    st.subheader("🎯 Résultats par marché")
    market_rows = []
    for market, label in MARKET_LABELS.items():
        subset = data[data["market"] == market]
        priced_subset = subset[subset["profit_count"] > 0]
        if subset.empty:
            market_rows.append({
                "Marché": label, "Pronostics réglés": 0, "Réussite": "—",
                "Probabilité moyenne": "—", "Résultat réel": "—",
                "Brier score": "—", "Paris avec cote": 0,
                "Profit net (unités)": "—", "ROI": "—",
            })
            continue
        market_bets = int(priced_subset["profit_count"].sum()) if not priced_subset.empty else 0
        market_profit = priced_subset["profit_sum"].sum() if not priced_subset.empty else 0.0
        roi = market_profit / market_bets if market_bets else None
        market_rows.append({
            "Marché": label,
            "Pronostics réglés": len(subset),
            "Réussite": f"{subset['outcome'].mean():.1%}",
            "Probabilité moyenne": f"{subset['probability'].mean():.1%}",
            "Résultat réel": f"{subset['outcome'].mean():.1%}",
            "Brier score": f"{subset['brier'].mean():.3f}",
            "Paris avec cote": market_bets,
            "Profit net (unités)": f"{market_profit:+.2f}" if market_bets else "—",
            "ROI": f"{roi:.1%}" if roi is not None else "—",
        })
    st.dataframe(pd.DataFrame(market_rows), use_container_width=True, hide_index=True)

    st.markdown("---")
    st.subheader("💶 Rentabilité par bookmaker")
    bookmaker_rows = []
    for bookmaker, profit_column in (
        ("Winamax", "profit_winamax"),
        ("Betclic", "profit_betclic"),
    ):
        priced_book = data.dropna(subset=[profit_column])
        bookmaker_rows.append({
            "Bookmaker": bookmaker,
            "Paris réglés": len(priced_book),
            "Profit net (unités)": (
                f"{priced_book[profit_column].sum():+.2f}"
                if not priced_book.empty else "—"
            ),
            "ROI (mise fixe 1 unité)": (
                f"{priced_book[profit_column].mean():.1%}"
                if not priced_book.empty else "—"
            ),
        })
    st.dataframe(
        pd.DataFrame(bookmaker_rows),
        use_container_width=True,
        hide_index=True,
    )
    st.caption(
        "Les résultats historiques enregistrés avant ce changement restent "
        "compatibles. Les nouvelles performances sont ventilées séparément "
        "pour Winamax et Betclic."
    )

    st.markdown("---")
    st.subheader("🧪 Calibration : probabilités annoncées vs résultats")
    calibration_rows = []
    for market, label in MARKET_LABELS.items():
        subset = data[data["market"] == market]
        if subset.empty:
            continue
        subset = subset.copy()
        subset["tranche"] = pd.cut(
            subset["probability"],
            bins=[0, .2, .4, .6, .8, 1.000001],
            labels=["0–20 %", "20–40 %", "40–60 %", "60–80 %", "80–100 %"],
            include_lowest=True,
        )
        grouped = subset.groupby("tranche", observed=False).agg(
            nombre=("outcome", "size"),
            probabilite_moyenne=("probability", "mean"),
            frequence_reelle=("outcome", "mean"),
        ).dropna()
        for tranche, row in grouped.iterrows():
            calibration_rows.append({
                "Marché": label,
                "Tranche annoncée": str(tranche),
                "Nombre": int(row["nombre"]),
                "Probabilité moyenne": f"{row['probabilite_moyenne']:.1%}",
                "Fréquence observée": f"{row['frequence_reelle']:.1%}",
            })
    if calibration_rows:
        st.dataframe(pd.DataFrame(calibration_rows), use_container_width=True, hide_index=True)
    else:
        st.info("Pas encore assez de prévisions réglées pour examiner la calibration.")

    st.markdown("---")
    st.subheader("🏆 Performances par championnat et marché")
    competition_rows = []
    for (competition, market), subset in data.groupby(["competition", "market"]):
        priced_subset = subset.dropna(subset=["profit"])
        competition_rows.append({
            "Championnat": competition,
            "Marché": MARKET_LABELS.get(market, market),
            "Pronostics réglés": len(subset),
            "Réussite": f"{subset['outcome'].mean():.1%}",
            "Brier score": f"{subset['brier'].mean():.3f}",
            "Paris avec cote": len(priced_subset),
            "Profit net (unités)": f"{priced_subset['profit'].sum():+.2f}" if not priced_subset.empty else "—",
            "ROI": f"{priced_subset['profit'].mean():.1%}" if not priced_subset.empty else "—",
        })
    st.dataframe(
        pd.DataFrame(competition_rows).sort_values(["Championnat", "Marché"]),
        use_container_width=True,
        hide_index=True,
    )

    st.markdown("---")
    st.subheader("📅 Évolution mensuelle")
    monthly = (
        data.groupby(["month", "market"])
        .agg(
            predictions=("outcome", "size"),
            hit_rate=("outcome", "mean"),
            brier=("brier", "mean"),
        )
        .reset_index()
    )
    monthly["Marché"] = monthly["market"].map(MARKET_LABELS)
    monthly_chart = monthly.pivot(index="month", columns="Marché", values="hit_rate")
    st.line_chart(monthly_chart, y_label="Taux de réussite", x_label="Mois")
    monthly_display = monthly.rename(columns={
        "month": "Mois",
        "predictions": "Pronostics réglés",
        "hit_rate": "Réussite",
        "brier": "Brier score",
    })
    st.dataframe(
        monthly_display[["Mois", "Marché", "Pronostics réglés", "Réussite", "Brier score"]],
        use_container_width=True,
        hide_index=True,
    )
    st.caption(
        "Ces statistiques deviennent pertinentes avec un échantillon conséquent. "
        "Un petit nombre de matchs peut produire des variations importantes."
    )
