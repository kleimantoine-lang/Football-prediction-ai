"""Chronological per-market blend-weight selection with an untouched holdout."""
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


def blend_lambdas(prediction, league, weight):
    if not 0.0 <= weight <= 1.0:
        raise ValueError("team_weight doit être compris entre 0 et 1.")
    return ((1-weight)*league["home"] + weight*prediction["lambda_home"],
            (1-weight)*league["away"] + weight*prediction["lambda_away"])


def season_label(match_date):
    """Return the football season label for a date (July-June)."""
    start_year = match_date.year if match_date.month >= 7 else match_date.year - 1
    return f"{start_year}-{str(start_year + 1)[-2:]}"


def actual_markets(hg, ag):
    total = int(hg) + int(ag)
    return {"over_1.5": int(total >= 2), "over_2.5": int(total >= 3),
            "over_3.5": int(total >= 4), "btts": int(hg > 0 and ag > 0)}


def new_metrics():
    return {m: {"n": 0, "brier": 0.0, "logloss": 0.0} for m in MARKETS}


def add_metrics(store, probabilities, actual):
    for market in MARKETS:
        p = min(max(float(probabilities[market]), 1e-12), 1-1e-12)
        y = int(actual[market])
        row = store[market]
        row["n"] += 1
        row["brier"] += (p-y)**2
        row["logloss"] += -(y*math.log(p) + (1-y)*math.log(1-p))


def metric_means(store):
    return {m: {"n": r["n"],
                "brier": r["brier"]/r["n"] if r["n"] else None,
                "logloss": r["logloss"]/r["n"] if r["n"] else None}
            for m, r in store.items()}


def select_market_weights(development):
    selected = {}
    for market in MARKETS:
        candidates = []
        for weight, store in development.items():
            row = metric_means(store)[market]
            if row["brier"] is not None:
                candidates.append(((row["brier"], row["logloss"]), weight))
        if not candidates:
            raise ValueError(f"Aucune donnée de développement pour {market}.")
        selected[market] = min(candidates)[1]
    return selected


def main():
    development = {w: new_metrics() for w in WEIGHTS}
    baseline_dev, selected_test, baseline_test = new_metrics(), new_metrics(), new_metrics()
    by_competition = defaultdict(new_metrics)
    by_season_competition = defaultdict(lambda: {"selected": new_metrics(), "baseline": new_metrics()})
    holdout_rows = []
    counts = {"development": 0, "holdout": 0, "skipped": 0}

    print("VALIDATION CHRONOLOGIQUE — POIDS DISTINCTS PAR MARCHÉ")
    print(f"Développement : {START_DATE} au {HOLDOUT_DATE - date.resolution}")
    print(f"Holdout intact : à partir du {HOLDOUT_DATE}")
    print("Poids testés : " + ", ".join(f"{w:.0%}" for w in WEIGHTS))
    print("Moteur 20 matchs ; Poisson brut ; calibration désactivée ; base en lecture seule.")

    with postgres_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION READ ONLY")
            cursor.execute("""
                SELECT id, match_date, competition, home_team_id, away_team_id,
                       home_goals, away_goals
                FROM public.matches
                WHERE match_date >= %s
                  AND home_goals IS NOT NULL AND away_goals IS NOT NULL
                  AND competition = ANY(%s)
                ORDER BY match_date, id
            """, (START_DATE, list(COMPETITIONS)))
            fixtures = cursor.fetchall()
            engine.RECENT_MATCHES = 20
            for (_mid, match_date, competition, home_id, away_id, hg, ag) in fixtures:
                try:
                    pred = engine.predict_expected_goals(
                        cursor, int(home_id), int(away_id), competition, as_of_date=match_date)
                    league = pred["league_averages"]
                    base_probs = calculate_market_probabilities(league["home"], league["away"])
                except (ValueError, TypeError, ZeroDivisionError, KeyError):
                    counts["skipped"] += 1
                    continue
                actual = actual_markets(hg, ag)
                if match_date < HOLDOUT_DATE:
                    counts["development"] += 1
                    add_metrics(baseline_dev, base_probs, actual)
                    for w in WEIGHTS:
                        lh, la = blend_lambdas(pred, league, w)
                        add_metrics(development[w], calculate_market_probabilities(lh, la), actual)
                else:
                    counts["holdout"] += 1
                    holdout_rows.append((competition, match_date, pred, league, actual, base_probs))

    weights = select_market_weights(development)
    dev_means = {w: metric_means(s) for w, s in development.items()}

    # Holdout is scored only after the four per-market weights are fixed.
    for competition, match_date, pred, league, actual, base_probs in holdout_rows:
        selected_probs = {}
        for market, weight in weights.items():
            lh, la = blend_lambdas(pred, league, weight)
            selected_probs[market] = calculate_market_probabilities(lh, la)[market]
        add_metrics(selected_test, selected_probs, actual)
        add_metrics(baseline_test, base_probs, actual)
        add_metrics(by_competition[competition], selected_probs, actual)
        season_bucket = by_season_competition[(season_label(match_date), competition)]
        add_metrics(season_bucket["selected"], selected_probs, actual)
        add_metrics(season_bucket["baseline"], base_probs, actual)

    dev_base = metric_means(baseline_dev)
    print("\nSÉLECTION SUR LE DÉVELOPPEMENT")
    print(f"{'Marché':<12} {'Poids':>8} {'Brier dev':>12} {'Brier base':>12}")
    for m in MARKETS:
        row = dev_means[weights[m]][m]
        print(f"{m:<12} {weights[m]:>7.0%} {row['brier']:>12.4f} {dev_base[m]['brier']:>12.4f}")

    chosen, base = metric_means(selected_test), metric_means(baseline_test)
    print("\nHOLDOUT — POIDS FIXÉS SUR LE DÉVELOPPEMENT")
    print(f"{'Marché':<12} {'N':>6} {'Brier choisi':>14} {'Brier base':>12} {'Δ Brier':>10} {'Δ LogLoss':>12}")
    for m in MARKETS:
        a, b = chosen[m], base[m]
        if a["brier"] is None or b["brier"] is None:
            print(f"{m:<12} données insuffisantes")
        else:
            print(f"{m:<12} {a['n']:>6} {a['brier']:>14.4f} {b['brier']:>12.4f} "
                  f"{a['brier']-b['brier']:>+10.4f} {a['logloss']-b['logloss']:>+12.4f}")

    print("\nHOLDOUT PAR COMPÉTITION — BRIER MOYEN DES 4 MARCHÉS")
    for comp in COMPETITIONS:
        means = metric_means(by_competition[comp])
        vals = [means[m]["brier"] for m in MARKETS if means[m]["brier"] is not None]
        score = sum(vals)/len(vals) if vals else float("nan")
        print(f"{comp:<18} matchs={means[MARKETS[0]]['n']:>5} | Brier moyen={score:.5f}")

    print("\\nSTABILITÉ DU HOLDOUT PAR SAISON ET COMPÉTITION — Δ BRIER (modèle - baseline)")
    print(f"{'Saison':<10} {'Compétition':<18} {'N':>5} " + " ".join(f"{m:>10}" for m in MARKETS))
    for (season, comp), stores in sorted(by_season_competition.items()):
        selected_rows = metric_means(stores["selected"])
        baseline_rows = metric_means(stores["baseline"])
        n = selected_rows[MARKETS[0]]["n"]
        deltas = []
        for market in MARKETS:
            a, b = selected_rows[market]["brier"], baseline_rows[market]["brier"]
            deltas.append("n/a" if a is None or b is None else f"{a-b:+.4f}")
        print(f"{season:<10} {comp:<18} {n:>5} " + " ".join(f"{d:>10}" for d in deltas))

    print(f"\nÉchantillon : développement={counts['development']}, holdout={counts['holdout']}, ignorés={counts['skipped']}")
    print("Holdout non utilisé pour choisir les poids. Aucun calibrateur ni aucune donnée modifiés.")
    print("Brier et LogLoss plus faibles = meilleures probabilités ; cela ne prouve pas la rentabilité.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
