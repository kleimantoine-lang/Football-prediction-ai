"""Out-of-sample comparison of raw, active and candidate Platt calibrators.

Training data ends before 2025-07-01. This script evaluates the 2025-26
season chronologically using only match history available before each fixture.
It is read-only and never writes to the database or model files.
"""
from __future__ import annotations

import math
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
REGISTRY_DIRS = {
    "Actif": ROOT_DIR / "models" / "calibrators",
    "Candidat": ROOT_DIR / "models" / "calibrators_candidate",
}
EPSILON = 1e-12


def load_registry(directory: Path, label: str) -> CalibrationRegistry:
    if not (directory / "registry.joblib").is_file():
        raise FileNotFoundError(
            f"Registre {label} introuvable : {directory / 'registry.joblib'}"
        )
    registry = CalibrationRegistry()
    registry.load_all(directory)
    return registry


def actual_outcomes(home_goals, away_goals):
    total = home_goals + away_goals
    return {
        "over_1.5": int(total >= 2),
        "over_2.5": int(total >= 3),
        "over_3.5": int(total >= 4),
        "btts": int(home_goals >= 1 and away_goals >= 1),
    }


def add_result(store, competition, version, market, probability, outcome):
    probability = max(EPSILON, min(1 - EPSILON, float(probability)))
    key = (competition, version, market)
    store[key].append((probability, int(outcome)))


def metrics(rows):
    if not rows:
        return None
    count = len(rows)
    brier = sum((p - y) ** 2 for p, y in rows) / count
    log_loss = -sum(
        y * math.log(p) + (1 - y) * math.log(1 - p)
        for p, y in rows
    ) / count
    return {"n": count, "brier": brier, "log_loss": log_loss}


def main():
    engine.RECENT_MATCHES = RECENT_MATCHES
    engine.VENUE_WEIGHT = VENUE_WEIGHT
    engine.GENERAL_WEIGHT = GENERAL_WEIGHT

    registries = {
        label: load_registry(directory, label)
        for label, directory in REGISTRY_DIRS.items()
    }

    print("=" * 72)
    print("VALIDATION HORS ÉCHANTILLON — CALIBRATEURS")
    print("=" * 72)
    print(f"Période test : {TEST_START} à {TEST_END} (fin exclue)")
    print("Entraînement arrêté avant le 01/07/2025")
    print(f"Historique moteur : {RECENT_MATCHES} matchs")
    print(f"Politique domicile/extérieur : {engine.VENUE_FALLBACK_POLICY}")
    print(f"Registre actif : {len(registries['Actif'].calibrators)} calibrateurs")
    print(f"Registre candidat : {len(registries['Candidat'].calibrators)} calibrateurs")
    print("Aucune écriture en base ou dans les modèles.")

    results = defaultdict(list)
    skipped_by_competition = defaultdict(int)
    tested_by_competition = defaultdict(int)
    target_count = 0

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
            target_count = len(matches)

            print(f"Matchs terminés disponibles dans la période : {target_count}")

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
                    actual = actual_outcomes(home_goals, away_goals)

                    for market in MARKETS:
                        add_result(
                            results, competition, "Brut",
                            market, raw[market], actual[market],
                        )
                        for label, registry in registries.items():
                            calibrated = registry.predict(
                                competition, market, raw[market]
                            )
                            add_result(
                                results, competition, label,
                                market, calibrated, actual[market],
                            )

                    tested_by_competition[competition] += 1

                except (ValueError, KeyError, TypeError, ZeroDivisionError):
                    skipped_by_competition[competition] += 1

                if index % 250 == 0:
                    print(f"Progression : {index}/{target_count}")

    print("\n" + "=" * 72)
    print("BILAN DES MATCHS")
    print("=" * 72)
    print(f"Matchs sources : {target_count}")
    total_tested = sum(tested_by_competition.values())
    total_skipped = sum(skipped_by_competition.values())
    print(f"Matchs évalués : {total_tested}")
    print(f"Matchs ignorés (historique insuffisant ou erreur de calcul) : {total_skipped}")
    for competition in sorted(set(tested_by_competition) | set(skipped_by_competition)):
        print(
            f"- {competition} : {tested_by_competition[competition]} évalués, "
            f"{skipped_by_competition[competition]} ignorés"
        )

    print("\n" + "=" * 72)
    print("Brier et Log Loss — plus bas = meilleur")
    print("=" * 72)
    competitions = sorted({key[0] for key in results})
    versions = ("Brut", "Actif", "Candidat")

    for competition in competitions:
        print(f"\n### {competition}")
        for market in MARKETS:
            print(f"  {market}")
            for version in versions:
                score = metrics(results[(competition, version, market)])
                if score is None:
                    print(f"    {version:10s} : aucune donnée")
                else:
                    print(
                        f"    {version:10s} : N={score['n']:4d} | "
                        f"Brier={score['brier']:.5f} | "
                        f"Log Loss={score['log_loss']:.5f}"
                    )

    print("\n" + "=" * 72)
    print("AGRÉGAT TOUS CHAMPIONNATS")
    print("=" * 72)
    for market in MARKETS:
        print(f"\n{market}")
        for version in versions:
            combined = []
            for competition in competitions:
                combined.extend(results[(competition, version, market)])
            score = metrics(combined)
            if score is None:
                print(f"  {version:10s} : aucune donnée")
            else:
                print(
                    f"  {version:10s} : N={score['n']:4d} | "
                    f"Brier={score['brier']:.5f} | "
                    f"Log Loss={score['log_loss']:.5f}"
                )

    print("\nFin de la validation. Aucun modèle actif n'a été modifié.")


if __name__ == "__main__":
    main()
