"""Paired bootstrap test for active vs candidate calibrators.

Uses the same out-of-sample season as validate_calibrators_supabase.py.
Positive delta means the candidate has a lower (better) Brier score.
Read-only: no database writes and no model files are modified.
"""
from __future__ import annotations

import random
import sys
from collections import defaultdict
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR))

from src.database.postgres import postgres_connection
from src.statistics import prediction_engine as engine
from src.statistics.calibrated_prediction import calculate_market_probabilities
from src.statistics.calibration import CalibrationRegistry

TEST_START = "2025-07-01"
TEST_END = "2026-07-01"
RECENT_MATCHES = 20
VENUE_WEIGHT = 0.60
GENERAL_WEIGHT = 0.40
MARKETS = ("over_1.5", "over_2.5", "over_3.5", "btts")
BOOTSTRAP_REPLICATES = 10_000
RANDOM_SEED = 20261205
ACTIVE_DIR = ROOT_DIR / "models" / "calibrators"
CANDIDATE_DIR = ROOT_DIR / "models" / "calibrators_candidate"


def load_registry(directory: Path, label: str) -> CalibrationRegistry:
    path = directory / "registry.joblib"
    if not path.is_file():
        raise FileNotFoundError(f"Registre {label} introuvable : {path}")
    registry = CalibrationRegistry()
    registry.load_all(directory)
    return registry


def get_outcomes(home_goals, away_goals):
    total = home_goals + away_goals
    return {
        "over_1.5": int(total >= 2),
        "over_2.5": int(total >= 3),
        "over_3.5": int(total >= 4),
        "btts": int(home_goals >= 1 and away_goals >= 1),
    }


def brier_delta(rows, indices=None):
    """Mean paired Brier(active) - Brier(candidate); positive favors candidate."""
    if indices is None:
        indices = range(len(rows))
    total = 0.0
    count = 0
    for index in indices:
        active_p, candidate_p, outcome = rows[index]
        total += (active_p - outcome) ** 2 - (candidate_p - outcome) ** 2
        count += 1
    return total / count if count else 0.0


def percentile(sorted_values, fraction):
    position = (len(sorted_values) - 1) * fraction
    lower = int(position)
    upper = min(lower + 1, len(sorted_values) - 1)
    weight = position - lower
    return sorted_values[lower] * (1 - weight) + sorted_values[upper] * weight


def bootstrap(rows, rng):
    n = len(rows)
    paired_differences = [
        (active_p - outcome) ** 2 - (candidate_p - outcome) ** 2
        for active_p, candidate_p, outcome in rows
    ]
    observed = sum(paired_differences) / n

    # Les écarts flottants minuscules ne doivent pas devenir de faux gains.
    if all(abs(delta) <= 1e-12 for delta in paired_differences):
        return {
            "n": n,
            "delta": 0.0,
            "low": 0.0,
            "high": 0.0,
            "bootstrap_positive": None,
            "identical": True,
        }

    samples = []
    wins = 0
    for _ in range(BOOTSTRAP_REPLICATES):
        indices = [rng.randrange(n) for _ in range(n)]
        delta = brier_delta(rows, indices)
        samples.append(delta)
        if delta > 0:
            wins += 1
    samples.sort()
    return {
        "n": n,
        "delta": observed,
        "low": percentile(samples, 0.025),
        "high": percentile(samples, 0.975),
        "bootstrap_positive": wins / BOOTSTRAP_REPLICATES,
        "identical": False,
    }


def show_result(label, rows, rng):
    if len(rows) < 2:
        print(f"{label}: échantillon insuffisant (N={len(rows)})")
        return
    result = bootstrap(rows, rng)
    if result["identical"]:
        print(
            f"{label:<34} N={result['n']:4d} | "
            "gain Brier=0.000000 | IC95% [0.000000, 0.000000] | "
            "registres identiques"
        )
        return

    verdict = (
        "IC 95 % entièrement positif"
        if result["low"] > 0
        else "IC 95 % recouvre zéro"
    )
    print(
        f"{label:<34} N={result['n']:4d} | "
        f"gain Brier={result['delta']:+.6f} | "
        f"IC95% [{result['low']:+.6f}, {result['high']:+.6f}] | "
        f"bootstrap > 0={result['bootstrap_positive']:.1%} | {verdict}"
    )


def main():
    engine.RECENT_MATCHES = RECENT_MATCHES
    engine.VENUE_WEIGHT = VENUE_WEIGHT
    engine.GENERAL_WEIGHT = GENERAL_WEIGHT

    active = load_registry(ACTIVE_DIR, "actif")
    candidate = load_registry(CANDIDATE_DIR, "candidat")

    print("=" * 90)
    print("BOOTSTRAP APPARIÉ — REGISTRE ACTIF VS CANDIDAT")
    print("=" * 90)
    print(f"Période test : {TEST_START} à {TEST_END} (fin exclue)")
    print(f"Réplications bootstrap : {BOOTSTRAP_REPLICATES:,}")
    print(f"Graine aléatoire : {RANDOM_SEED}")
    print("Gain positif = Brier du candidat inférieur à celui de l'actif.")
    print("Test en lecture seule : aucune écriture en base ou dans les modèles.")
    print(
        f"Registre actif : {len(active.calibrators)} | "
        f"candidat : {len(candidate.calibrators)}"
    )

    grouped = defaultdict(list)
    skipped = defaultdict(int)
    total = 0

    with postgres_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT id, competition, match_date, home_team_id, away_team_id,
                       home_goals, away_goals
                FROM public.matches
                WHERE match_date >= %s AND match_date < %s
                  AND home_goals IS NOT NULL AND away_goals IS NOT NULL
                ORDER BY match_date ASC, id ASC
                """,
                (TEST_START, TEST_END),
            )
            matches = cursor.fetchall()
            total = len(matches)
            print(f"Matchs terminés disponibles : {total}")

            for index, match in enumerate(matches, start=1):
                (
                    match_id, competition, match_date, home_id, away_id,
                    home_goals, away_goals,
                ) = match
                try:
                    prediction = engine.predict_expected_goals(
                        cursor, home_id, away_id, competition,
                        as_of_date=match_date,
                    )
                    raw = calculate_market_probabilities(
                        prediction["lambda_home"],
                        prediction["lambda_away"],
                    )
                    actual = get_outcomes(home_goals, away_goals)

                    for market in MARKETS:
                        active_p = active.predict(competition, market, raw[market])
                        candidate_p = candidate.predict(
                            competition, market, raw[market]
                        )
                        grouped[(competition, market)].append(
                            (float(active_p), float(candidate_p), actual[market])
                        )
                        grouped[("TOUS", market)].append(
                            (float(active_p), float(candidate_p), actual[market])
                        )
                except (ValueError, KeyError, TypeError, ZeroDivisionError):
                    skipped[competition] += 1

                if index % 250 == 0:
                    print(f"Progression : {index}/{total}")

    print("\n" + "=" * 90)
    print("RÉSULTATS : DIFFÉRENCE APPARIÉE DU BRIER SCORE")
    print("=" * 90)
    print("Gain positif = amélioration du candidat. L'IC bootstrap décrit l'incertitude.")
    print("Le taux de réplications positives n'est pas une probabilité que le modèle soit meilleur.")
    rng = random.Random(RANDOM_SEED)

    competitions = sorted({
        competition
        for competition, market in grouped
        if competition != "TOUS"
    })
    for competition in competitions:
        print(f"\n### {competition}")
        for market in MARKETS:
            show_result(
                market,
                grouped[(competition, market)],
                rng,
            )

    print("\n### AGRÉGAT TOUS CHAMPIONNATS")
    for market in MARKETS:
        show_result(market, grouped[("TOUS", market)], rng)

    evaluated = len(grouped[("TOUS", MARKETS[0])])
    print("\n" + "=" * 90)
    print(f"Matchs disponibles : {total}")
    print(f"Matchs évalués : {evaluated}")
    print(f"Matchs ignorés : {sum(skipped.values())}")
    for competition, count in sorted(skipped.items()):
        print(f"- {competition} : {count}")
    print("\nFin du bootstrap. Aucun registre actif n'a été modifié.")


if __name__ == "__main__":
    main()
