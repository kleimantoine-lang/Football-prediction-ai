"""Chronological weight selection and untouched holdout validation for goal markets.

Selects one team-model blend weight on development data (before 2025-07-01),
then evaluates that fixed weight once on the later holdout. PostgreSQL is
read-only and calibrated artifacts are never loaded or modified.
"""
from __future__ import annotations

import math
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.database.postgres import postgres_connection
from src.statistics import prediction_engine as engine
from src.statistics.calibrated_prediction import calculate_market_probabilities

START_DATE = date(2023, 8, 1)
HOLDOUT_DATE = date(2025, 7, 1)
COMPETITIONS = ("Premier League", "Bundesliga", "Liga", "Serie A", "Ligue 1")
MARKETS = ("over_1.5", "over_2.5", "over_3.5", "btts")
WEIGHTS = tuple(round(i * 0.05, 2) for i in range(11))


def blend_lambdas(model: dict, league: dict, team_weight: float) -> tuple[float, float]:
    if not 0.0 <= team_weight <= 1.0:
        raise ValueError("team_weight doit être compris entre 0 et 1.")
    return (
        (1.0 - team_weight) * league["home"] + team_weight * model["lambda_home"],
        (1.0 - team_weight) * league["away"] + team_weight * model["lambda_away"],
    )


def actual_markets(home_goals: int, away_goals: int) -> dict[str, int]:
    total = int(home_goals) + int(away_goals)
    return {
        "over_1.5": int(total >= 2),
        "over_2.5": int(total >= 3),
        "over_3.5": int(total >= 4),
        "btts": int(home_goals > 0 and away_goals > 0),
    }


def new_metrics():
    return {market: {"n": 0, "brier": 0.0, "logloss": 0.0} for market in MARKETS}


def add_metrics(store, probabilities: dict, actual: dict) -> None:
    for market in MARKETS:
        p = min(max(float(probabilities[market]), 1e-12), 1.0 - 1e-12)
        y = int(actual[market])
        row = store[market]
        row["n"] += 1
        row["brier"] += (p - y) ** 2
        row["logloss"] += -(y * math.log(p) + (1 - y) * math.log(1 - p))


def metric_means(store) -> dict:
    return {
        market: {
            "n": row["n"],
            "brier": row["brier"] / row["n"] if row["n"] else None,
            "logloss": row["logloss"] / row["n"] if row["n"] else None,
        }
        for market, row in store.items()
    }


def selection_score(metrics: dict) -> tuple[float, float]:
    """Equal-market mean Brier, then equal-market mean LogLoss for tie-breaking."""
    briers = [metrics[m]["brier"] for m in MARKETS if metrics[m]["brier"] is not None]
    losses = [metrics[m]["logloss"] for m in MARKETS if metrics[m]["logloss"] is not None]
    if len(briers) != len(MARKETS) or len(losses) != len(MARKETS):
        return (math.inf, math.inf)
    return (sum(briers) / len(briers), sum(losses) / len(losses))


def probabilities_for(home_lambda: float, away_lambda: float) -> dict:
    return calculate_market_probabilities(home_lambda, away_lambda)


def main() -> int:
    development = {weight: new_metrics() for weight in WEIGHTS}
    development_baseline = new_metrics()
    holdout_selected = new_metrics()
    holdout_baseline = new_metrics()
    selected_by_competition = defaultdict(new_metrics)
    counts = {"development": 0, "holdout": 0, "skipped": 0}

    print("VALIDATION CHRONOLOGIQUE — MOTEUR DE BUTS")
    print(f"Développement : {START_DATE} au {HOLDOUT_DATE - date.resolution}")
    print(f"Holdout intact : à partir du {HOLDOUT_DATE}")
    print(f"Poids testés : {', '.join(f'{w:.2f}' for w in WEIGHTS)}")
    print("Moteur 20 matchs ; Poisson brut ; calibration désactivée ; base en lecture seule.")

    with postgres_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION READ ONLY")
            cursor.execute(
                """
                SELECT id, match_date, competition, home_team_id, away_team_id,
                       home_goals, away_goals
                FROM public.matches
                WHERE match_date >= %s
                  AND home_goals IS NOT NULL AND away_goals IS NOT NULL
                  AND competition = ANY(%s)
                ORDER BY match_date, id
                """,
                (START_DATE, list(COMPETITIONS)),
            )
            fixtures = cursor.fetchall()

            engine.RECENT_MATCHES = 20
            for (_match_id, match_date, competition, home_id, away_id, hg, ag) in fixtures:
                try:
                    prediction = engine.predict_expected_goals(
                        cursor, int(home_id), int(away_id), competition, as_of_date=match_date
                    )
                    league = prediction["league_averages"]
                    baseline_probs = probabilities_for(league["home"], league["away"])
                except (ValueError, TypeError, ZeroDivisionError, KeyError):
                    counts["skipped"] += 1
                    continue

                actual = actual_markets(hg, ag)
                if match_date < HOLDOUT_DATE:
                    counts["development"] += 1
                    add_metrics(development_baseline, baseline_probs, actual)
                    for weight in WEIGHTS:
                        lh, la = blend_lambdas(prediction, league, weight)
                        add_metrics(development[weight], probabilities_for(lh, la), actual)
                else:
                    counts["holdout"] += 1
                    add_metrics(holdout_baseline, baseline_probs, actual)
                    selected_by_competition[competition]  # initialize bucket
                    # Holdout is scored after selecting the fixed development weight below.
                    # Keep the model inputs and actuals for this small evaluation window.
                    holdout_rows.append((competition, prediction, league, actual, baseline_probs))

    development_means = {w: metric_means(store) for w, store in development.items()}
    selected_weight = min(WEIGHTS, key=lambda w: selection_score(development_means[w]))

    # Re-score the saved holdout observations using the one development-selected weight.
    for competition, prediction, league, actual, baseline_probs in holdout_rows:
        lh, la = blend_lambdas(prediction, league, selected_weight)
        selected_probs = probabilities_for(lh, la)
        add_metrics(holdout_selected, selected_probs, actual)
        add_metrics(selected_by_competition[competition], selected_probs, actual)

    print("\nSÉLECTION SUR LE DÉVELOPPEMENT — MOYENNE DES 4 BRIER")
    for weight in WEIGHTS:
        score = selection_score(development_means[weight])
        print(f"Poids équipes {weight:>4.0%} : Brier moyen {score[0]:.5f} | LogLoss moyen {score[1]:.5f}")
    print(f"\nPoids retenu (développement uniquement) : {selected_weight:.0%} équipes")

    def report(title: str, selected, baseline):
        print(f"\n{title}")
        print(f"{'Marché':<12} {'N':>6} {'Brier choisi':>14} {'Brier base':>12} {'Δ Brier':>10} {'Δ LogLoss':>12}")
        chosen, base = metric_means(selected), metric_means(baseline)
        for market in MARKETS:
            a, b = chosen[market], base[market]
            if a["brier"] is None or b["brier"] is None:
                print(f"{market:<12} données insuffisantes")
                continue
            print(f"{market:<12} {a['n']:>6} {a['brier']:>14.4f} {b['brier']:>12.4f} "
                  f"{a['brier']-b['brier']:>+10.4f} {a['logloss']-b['logloss']:>+12.4f}")

    report("HOLDOUT — POIDS FIXÉ, COMPARAISON AU BASELINE", holdout_selected, holdout_baseline)
    print("\nHOLDOUT PAR COMPÉTITION — BRIER MOYEN DES 4 MARCHÉS")
    for competition in COMPETITIONS:
        means = metric_means(selected_by_competition[competition])
        score = selection_score(means)
        n = means[MARKETS[0]]["n"]
        print(f"{competition:<18} matchs={n:>5} | Brier moyen={score[0]:.5f}")

    print("\nÉchantillon : "
          f"développement={counts['development']}, holdout={counts['holdout']}, "
          f"ignorés={counts['skipped']}")
    print("Le holdout n'a pas servi à choisir le poids. Aucun calibrateur ni aucune donnée modifiés.")
    print("Brier et LogLoss plus faibles = meilleures probabilités ; cela ne prouve pas la rentabilité.")
    return 0


if __name__ == "__main__":
    holdout_rows = []
    raise SystemExit(main())
