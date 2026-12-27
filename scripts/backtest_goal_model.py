"""Chronological, leakage-safe backtest of the goal prediction engine.

Evaluates the production 20-match team form against a league-average Poisson
baseline. Uses raw probabilities only; active calibration artifacts are never
loaded or modified.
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
MARKETS = {
    "over_1.5": "Over 1.5",
    "over_2.5": "Over 2.5",
    "over_3.5": "Over 3.5",
    "btts": "BTTS",
}


def log_loss(probability: float, outcome: int) -> float:
    probability = min(max(float(probability), 1e-12), 1.0 - 1e-12)
    return -(
        outcome * math.log(probability)
        + (1 - outcome) * math.log(1.0 - probability)
    )


def add_result(store, market, probability, outcome):
    probability = min(max(float(probability), 0.0), 1.0)
    store[market]["n"] += 1
    store[market]["brier"] += (probability - outcome) ** 2
    store[market]["logloss"] += log_loss(probability, outcome)


def print_results(title, results):
    print(f"\\n{title}")
    print("-" * 76)
    print(f"{'Marché':<14} {'N':>6} {'Brier':>12} {'LogLoss':>12}")
    for market, label in MARKETS.items():
        row = results[market]
        n = row["n"]
        if not n:
            print(f"{label:<14} {0:>6} {'—':>12} {'—':>12}")
            continue
        print(
            f"{label:<14} {n:>6} "
            f"{row['brier'] / n:>12.4f} "
            f"{row['logloss'] / n:>12.4f}"
        )


def main() -> int:
    engine.RECENT_MATCHES = 20
    engine.VENUE_WEIGHT = 0.60
    engine.GENERAL_WEIGHT = 0.40

    model = defaultdict(lambda: {"n": 0, "brier": 0.0, "logloss": 0.0})
    baseline = defaultdict(lambda: {"n": 0, "brier": 0.0, "logloss": 0.0})
    skipped = 0
    evaluated = 0

    print("BACKTEST CHRONOLOGIQUE — MARCHÉS DE BUTS")
    print(f"Période des matchs évalués : depuis {START_DATE}")
    print("Forme des équipes : 20 derniers matchs, uniquement avant le match évalué")
    print("Calibration : désactivée (probabilités brutes)")
    print("Référence : Poisson basé sur les moyennes du championnat")
    print("Aucune donnée ni aucun calibrateur ne seront modifiés.")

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
                  AND competition IN (
                      'Premier League', 'Bundesliga', 'Liga', 'Serie A', 'Ligue 1'
                  )
                ORDER BY match_date, id
                """,
                (START_DATE,),
            )
            fixtures = cursor.fetchall()

            for match_id, match_date, competition, home_id, away_id, home_goals, away_goals in fixtures:
                try:
                    prediction = engine.predict_expected_goals(
                        cursor,
                        int(home_id),
                        int(away_id),
                        competition,
                        as_of_date=match_date,
                    )
                except (ValueError, TypeError, ZeroDivisionError):
                    skipped += 1
                    continue

                raw = calculate_market_probabilities(
                    prediction["lambda_home"], prediction["lambda_away"]
                )
                league = prediction["league_averages"]
                league_reference = calculate_market_probabilities(
                    league["home"], league["away"]
                )

                actual_total = int(home_goals) + int(away_goals)
                outcomes = {
                    "over_1.5": int(actual_total >= 2),
                    "over_2.5": int(actual_total >= 3),
                    "over_3.5": int(actual_total >= 4),
                    "btts": int(int(home_goals) > 0 and int(away_goals) > 0),
                }

                for market in MARKETS:
                    add_result(model, market, raw[market], outcomes[market])
                    add_result(
                        baseline, market, league_reference[market], outcomes[market]
                    )
                evaluated += 1

    print_results("MOTEUR ACTUEL — POISSON + FORME DES ÉQUIPES", model)
    print_results("BASELINE — MOYENNES DU CHAMPIONNAT UNIQUEMENT", baseline)

    print("\\nÉCART DU MOTEUR PAR RAPPORT AU BASELINE (négatif = meilleur)")
    print("-" * 76)
    for market, label in MARKETS.items():
        n = model[market]["n"]
        if not n or n != baseline[market]["n"]:
            print(f"{label:<14} échantillon insuffisant")
            continue
        model_brier = model[market]["brier"] / n
        base_brier = baseline[market]["brier"] / n
        model_log = model[market]["logloss"] / n
        base_log = baseline[market]["logloss"] / n
        print(
            f"{label:<14} Brier {model_brier - base_brier:+.4f} "
            f"| LogLoss {model_log - base_log:+.4f}"
        )

    print(f"\\nMatchs évalués : {evaluated}")
    print(f"Matchs ignorés (historique insuffisant) : {skipped}")
    print("Note : ce backtest mesure la qualité probabiliste, pas la rentabilité.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
