"""Reusable, beginner-friendly visual components for prediction screens."""
import streamlit as st


MARKET_EXPLANATIONS = {
    "over_1.5": (
        "Il faut au moins 2 buts au total dans le match, peu importe l'équipe qui marque."
    ),
    "over_2.5": (
        "Il faut au moins 3 buts au total dans le match."
    ),
    "over_3.5": (
        "Il faut au moins 4 buts au total dans le match."
    ),
    "btts": (
        "Les deux équipes doivent marquer au moins un but. Un score de 1-0 ne suffit pas."
    ),
}


def probability_label(probability):
    """Describe an estimated probability without presenting it as certainty."""
    if probability >= 0.75:
        return "Estimation élevée", "success"
    if probability >= 0.60:
        return "Estimation intermédiaire", "info"
    return "Estimation prudente", "warning"


def render_market_card(market, label, probability, bookmaker_value=None):
    """Render one market as a readable card with progressive details."""
    probability = max(0.0, min(1.0, float(probability)))
    description = MARKET_EXPLANATIONS.get(
        market,
        "Cette valeur est une estimation calculée à partir des données historiques."
    )
    status, tone = probability_label(probability)

    with st.container(border=True):
        top_left, top_right = st.columns([3, 1])
        with top_left:
            st.markdown(f"#### {label}")
            st.caption(description)
        with top_right:
            getattr(st, tone)(status)

        st.progress(probability, text=f"{probability:.0%} de chances estimées")

        if bookmaker_value:
            odds = bookmaker_value["bookmaker_odds"]
            fair = bookmaker_value["fair_odds"]
            ev = bookmaker_value["expected_value"]
            st.divider()
            c1, c2, c3 = st.columns(3)
            c1.metric("Cote proposée", f"{odds:.2f}")
            c2.metric("Cote estimée juste", f"{fair:.2f}")
            c3.metric("EV théorique", f"{ev:+.1%}")
            if ev > 0:
                st.success(
                    "La cote proposée est supérieure à la cote estimée juste. "
                    "La valeur attendue est positive selon le modèle."
                )
            elif ev == 0:
                st.info("La cote est proche du point d'équilibre théorique.")
            else:
                st.warning(
                    "La cote proposée est trop faible par rapport à l'estimation du modèle."
                )
            with st.expander("Comprendre la cote et l'EV"):
                st.write(
                    "La cote juste correspond au prix théorique associé à la probabilité "
                    "estimée. L'EV indique le rendement moyen théorique par unité misée "
                    "sur un grand nombre de paris comparables, si le modèle est bien calibré."
                )
        with st.expander("Comment lire cette probabilité ?"):
            st.write(
                f"Sur 100 situations comparables, le modèle estime qu'environ "
                f"{probability * 100:.0f} pourraient être gagnantes. Ce n'est pas une "
                "promesse pour ce match précis."
            )


def render_probability_legend():
    """Explain the visual vocabulary once per screen."""
    with st.expander("Comment lire les couleurs et les pourcentages ?"):
        st.markdown(
            "- **Vert / estimation élevée** : probabilité estimée élevée, sans garantie.\n"
            "- **Bleu / estimation intermédiaire** : scénario possible, à comparer aux autres.\n"
            "- **Orange / estimation prudente** : davantage d'incertitude.\n"
            "- **EV positive** : cote potentiellement intéressante selon le modèle.\n"
            "- **Données insuffisantes** : ne pas interpréter le résultat comme fiable."
        )
