"""Compare goal-model variants on one identical chronological sample.

Variants: league baseline, recent 10, current 20, 50% blend, and conservative
25% blend. Read-only; chronological; raw Poisson probabilities only.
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
COMPETITIONS = ("Premier League", "Bundesliga", "Liga", "Serie A", "Ligue 1")
MARKETS = {
    "over_1.5": "Over 1.5",
    "over_2.5": "Over 2.5",
    "over_3.5": "Over 3.5",
    "btts": "BTTS",
}
VARIANTS = (
    ("league_baseline", "Baseline championnat"),
    ("recent_10", "Forme équipes — 10 matchs"),
    ("current_20", "Moteur actuel — 20 matchs"),
    ("blend_50", "Mixte — 50 % équipes"),
    ("blend_25", "Prudent — 25 % équipes"),
)


def log_loss(probability: float, outcome: int) -> float:
    probability = min(max(float(probability), 1e-12), 1.0 - 1e-12)
    return -(outcome * math.log(probability) + (1 - outcome) * math.log(1.0 - probability))


def new_store():
    return defaultdict(lambda: {"n": 0, "brier": 0.0, "logloss": 0.0})


def add_result(store, market: str, probability: float, outcome: int) -> None:
    probability = float(probability)
    if not math.isfinite(probability):
        raise ValueError(f"Probabilité non finie pour {market}: {probability}")
    probability = min(max(probability, 0.0), 1.0)
    store[market]["n"] += 1
    store[market]["brier"] += (probability - outcome) ** 2
    store[market]["logloss"] += log_loss(probability, outcome)


def blend_lambdas(model_prediction: dict, league_averages: dict, team_weight: float):
    """Shrink team-model expected goals toward league-average expected goals."""
    if not 0.0 <= team_weight <= 1.0:
        raise ValueError("team_weight doit être compris entre 0 et 1.")
    return {
        "home": (1.0 - team_weight) * league_averages["home"] + team_weight * model_prediction["lambda_home"],
        "away": (1.0 - team_weight) * league_averages["away"] + team_weight * model_prediction["lambda_away"],
    }


def outcomes_for(home_goals: int, away_goals: int) -> dict[str, int]:
    total = int(home_goals) + int(away_goals)
    return {
        "over_1.5": int(total >= 2),
        "over_2.5": int(total >= 3),
        "over_3.5": int(total >= 4),
        "btts": int(int(home_goals) > 0 and int(away_goals) > 0),
    }


def print_table(title: str, store) -> None:
    print(f"\n{title}")
    print("-" * 76)
    print(f"{'Marché':<14} {'N':>6} {'Brier':>12} {'LogLoss':>12}")
    for market, label in MARKETS.items():
        row = store[market]
        n = row["n"]
        if not n:
            print(f"{label:<14} {0:>6} {'—':>12} {'—':>12}")
            continue
        print(f"{label:<14} {n:>6} {row['brier'] / n:>12.4f} {row['logloss'] / n:>12.4f}")


def main() -> int:
    results = {key: new_store() for key, _ in VARIANTS}
    evaluated = skipped = 0

    print("BACKTEST COMPARATIF — VARIANTES DU MOTEUR DE BUTS")
    print(f"Période : depuis {START_DATE}")
    print("Échantillon commun : toutes les variantes utilisent exactement les mêmes matchs.")
    print("Variantes : baseline, 10 matchs, 20 matchs, mélange 50 %, mélange 25 %.")
    print("Calibration désactivée ; PostgreSQL en lecture seule ; calibrateurs intacts.")

    with postgres_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION READ ONLY")
            cursor.execute(
                """
                SELECT id, match_date, competition, home_team_id, away_team_id,
                       home_goals, away_goals
                FROM public.matches
                WHERE match_date >= %s
                  AND home_goals IS NOT NULL
                  AND away_goals IS NOT NULL
                  AND competition = ANY(%s)
                ORDER BY match_date, id
                """,
                (START_DATE, list(COMPETITIONS)),
            )
            fixtures = cursor.fetchall()

            for (_match_id, match_date, competition, home_id, away_id, home_goals, away_goals) in fixtures:
                try:
                    engine.RECENT_MATCHES = 10
                    short_prediction = engine.predict_expected_goals(
                        cursor, int(home_id), int(away_id), competition, as_of_date=match_date
                    )
                    engine.RECENT_MATCHES = 20
                    current_prediction = engine.predict_expected_goals(
                        cursor, int(home_id), int(away_id), competition, as_of_date=match_date
                    )
                except (ValueError, TypeError, ZeroDivisionError):
                    skipped += 1
                    continue

                league = current_prediction["league_averages"]
                blend_50 = blend_lambdas(current_prediction, league, 0.50)
                blend_25 = blend_lambdas(current_prediction, league, 0.25)

                probabilities = {
                    "league_baseline": calculate_market_probabilities(league["home"], league["away"]),
                    "recent_10": calculate_market_probabilities(
                        short_prediction["lambda_home"], short_prediction["lambda_away"]
                    ),
                    "current_20": calculate_market_probabilities(
                        current_prediction["lambda_home"], current_prediction["lambda_away"]
                    ),
                    "blend_50": calculate_market_probabilities(blend_50["home"], blend_50["away"]),
                    "blend_25": calculate_market_probabilities(blend_25["home"], blend_25["away"]),
                }
                total = int(home_goals) + int(away_goals)
                actual = {
                    "over_1.5": int(total >= 2),
                    "over_2.5": int(total >= 3),
                    "over_3.5": int(total >= 4),
                    "btts": int(int(home_goals) > 0 and int(away_goals) > 0),
                }
                for variant, _label in VARIANTS:
                    for market in MARKETS:
                        add_result(results[variant], market, probabilities[variant][market], actual[market])
                evaluated += 1

    for key, label in VARIANTS:
        print_table(label, results[key])

    print("\nÉCARTS PAR RAPPORT AU BASELINE (négatif = meilleur)")
    print("-" * 76)
    print(f"{'Variante':<25} {'Marché':<12} {'Δ Brier':>10} {'Δ LogLoss':>12}")
    baseline = results["league_baseline"]
    for key, label in VARIANTS[1:]:
        for market, market_label in MARKETS.items():
            n = results[key][market]["n"]
            if not n or n != baseline[market]["n"]:
                print(f"{label:<25} {market_label:<12} {'—':>10} {'—':>12}")
                continue
            brier_delta = results[key][market]["brier"] / n - baseline[market]["brier"] / n
            log_delta = results[key][market]["logloss"] / n - baseline[market]["logloss"] / n
            print(f"{label:<25} {market_label:<12} {brier_delta:>+10.4f} {log_delta:>+12.4f}")

    print(f"\nMatchs évalués sur l'échantillon commun : {evaluated}")
    print(f"Matchs ignorés (historique insuffisant) : {skipped}")
    print("Lecture seule : aucune donnée PostgreSQL ni aucun calibrateur modifié.")
    print("Brier et LogLoss plus faibles = meilleures probabilités. Ce test ne mesure pas la rentabilité.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
