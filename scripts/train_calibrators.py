"""
Entraînement des calibrateurs Platt.

Les prédictions historiques sont recalculées à la date de chaque match.
Les résultats futurs ne sont donc pas utilisés pour prédire ce match.

Période d'entraînement : 2016-07-01 à 2025-07-01.
"""

import hashlib
import json
import math
import os
import platform
import subprocess
import sys
from datetime import datetime, timezone
from collections import defaultdict
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from src.database.postgres import postgres_connection
from src.statistics import prediction_engine as engine
from src.statistics.calibration import (
    PlattCalibrator,
    CalibrationRegistry,
)


# --------------------------------------------------
# CONFIGURATION
# --------------------------------------------------

# Permet de tester un nouveau registre sans écraser les calibrateurs actifs.
MODEL_DIR = Path(
    os.environ.get(
        "CALIBRATOR_OUTPUT_DIR",
        str(ROOT_DIR / "models" / "calibrators"),
    )
)
if not MODEL_DIR.is_absolute():
    MODEL_DIR = ROOT_DIR / MODEL_DIR

TRAIN_START = "2016-07-01"
TRAIN_END = "2025-07-01"

RECENT_MATCHES = 20
VENUE_WEIGHT = 0.60
GENERAL_WEIGHT = 0.40

MIN_SAMPLES = 100
MAX_GOALS = 15

MARKETS = [
    "over_1.5",
    "over_2.5",
    "over_3.5",
    "btts",
]


# --------------------------------------------------
# PROBABILITÉS DE POISSON
# --------------------------------------------------

def poisson_distribution(lam, max_goals=MAX_GOALS):
    """Construit une distribution de Poisson normalisée."""

    if lam < 0:
        raise ValueError("Lambda ne peut pas être négatif.")

    probabilities = []

    for goals in range(max_goals + 1):
        probability = (
            math.exp(-lam)
            * (lam ** goals)
            / math.factorial(goals)
        )
        probabilities.append(probability)

    total = sum(probabilities)

    if total <= 0:
        raise ValueError("Distribution de Poisson invalide.")

    return [p / total for p in probabilities]


def calculate_market_probabilities(lambda_home, lambda_away):
    """Calcule les probabilités des quatre marchés."""

    home = poisson_distribution(lambda_home)
    away = poisson_distribution(lambda_away)

    total_goals = [0.0] * (MAX_GOALS * 2 + 1)

    for home_goals, p_home in enumerate(home):
        for away_goals, p_away in enumerate(away):
            total_goals[home_goals + away_goals] += p_home * p_away

    def over_probability(line):
        under_or_equal = sum(total_goals[:line + 1])
        return 1.0 - under_or_equal

    btts = (1.0 - home[0]) * (1.0 - away[0])

    return {
        "over_1.5": over_probability(1),
        "over_2.5": over_probability(2),
        "over_3.5": over_probability(3),
        "btts": btts,
    }


# --------------------------------------------------
# RÉSULTATS RÉELS
# --------------------------------------------------

def calculate_real_outcomes(home_goals, away_goals):
    total_goals = home_goals + away_goals

    return {
        "over_1.5": int(total_goals >= 2),
        "over_2.5": int(total_goals >= 3),
        "over_3.5": int(total_goals >= 4),
        "btts": int(home_goals >= 1 and away_goals >= 1),
    }


# --------------------------------------------------
# CHARGEMENT DES MATCHS
# --------------------------------------------------

def load_matches(cursor):
    cursor.execute(
        """
        SELECT
            id,
            competition,
            match_date,
            home_team_id,
            away_team_id,
            home_goals,
            away_goals
        FROM matches
        WHERE match_date >= %s
          AND match_date < %s
          AND home_goals IS NOT NULL
          AND away_goals IS NOT NULL
        ORDER BY match_date ASC, id ASC
        """,
        (TRAIN_START, TRAIN_END),
    )

    return cursor.fetchall()


# --------------------------------------------------
# CONSTRUCTION DES DONNÉES
# --------------------------------------------------

def build_training_data(cursor, matches):
    data = defaultdict(
        lambda: {
            "probabilities": [],
            "outcomes": [],
        }
    )

    processed = 0
    skipped = 0

    for index, match in enumerate(matches, start=1):
        (
            match_id,
            competition,
            match_date,
            home_team_id,
            away_team_id,
            home_goals,
            away_goals,
        ) = match

        try:
            prediction = engine.predict_expected_goals(
                cursor,
                home_team_id,
                away_team_id,
                competition,
                as_of_date=match_date,
            )

            probabilities = calculate_market_probabilities(
                prediction["lambda_home"],
                prediction["lambda_away"],
            )

            outcomes = calculate_real_outcomes(home_goals, away_goals)

            for market in MARKETS:
                key = (competition, market)
                data[key]["probabilities"].append(probabilities[market])
                data[key]["outcomes"].append(outcomes[market])

            processed += 1

        except (ValueError, KeyError, TypeError, ZeroDivisionError):
            skipped += 1

        if index % 500 == 0:
            print(
                f"Progression : {index}/{len(matches)} "
                f"| Traités : {processed} "
                f"| Ignorés : {skipped}"
            )

    return data, processed, skipped


# --------------------------------------------------
# TRAÇABILITÉ DE L'ENTRAÎNEMENT
# --------------------------------------------------

def _sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_provenance_manifest(registry, data, processed, skipped):
    """Écrit les métadonnées de provenance après la sauvegarde du registre."""
    artifact_path = MODEL_DIR / "registry.joblib"
    if not artifact_path.is_file():
        raise FileNotFoundError(f"Registre sauvegardé introuvable : {artifact_path}")

    source_files = (
        ROOT_DIR / "scripts" / "train_calibrators.py",
        ROOT_DIR / "src" / "statistics" / "prediction_engine.py",
        ROOT_DIR / "src" / "statistics" / "calibration.py",
    )
    try:
        git_commit = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=ROOT_DIR,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        git_commit = None

    per_calibrator = {}
    for (competition, market), calibrator in sorted(registry.calibrators.items()):
        per_calibrator[f"{competition}|{market}"] = {
            "training_samples": int(calibrator.training_samples),
            "min_samples": int(calibrator.min_samples),
        }

    manifest = {
        "schema_version": 1,
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "artifact": {
            "filename": artifact_path.name,
            "size_bytes": artifact_path.stat().st_size,
            "sha256": _sha256_file(artifact_path),
        },
        "training": {
            "method": "Platt Scaling",
            "source_table": "public.matches",
            "start_inclusive": TRAIN_START,
            "end_exclusive": TRAIN_END,
            "recent_matches": RECENT_MATCHES,
            "venue_weight": VENUE_WEIGHT,
            "general_weight": GENERAL_WEIGHT,
            "min_recent_matches": engine.MIN_RECENT_MATCHES,
            "min_venue_matches": engine.MIN_VENUE_MATCHES,
            "venue_fallback_policy": engine.VENUE_FALLBACK_POLICY,
            "min_samples": MIN_SAMPLES,
            "markets": MARKETS,
            "matches_total": int(processed + skipped),
            "matches_processed": int(processed),
            "matches_skipped": int(skipped),
            "git_commit": git_commit,
            "python_version": platform.python_version(),
        },
        "calibrators": per_calibrator,
        "source_sha256": {
            str(path.relative_to(ROOT_DIR)): _sha256_file(path)
            for path in source_files if path.is_file()
        },
    }

    manifest_path = MODEL_DIR / "provenance.json"
    temporary_path = manifest_path.with_suffix(".json.tmp")
    temporary_path.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    temporary_path.replace(manifest_path)
    print(f"Manifeste de provenance sauvegardé : {manifest_path}")


# --------------------------------------------------
# ENTRAÎNEMENT ET SAUVEGARDE
# --------------------------------------------------

def train_calibrators(data):
    registry = CalibrationRegistry()

    print("\nENTRAÎNEMENT DES CALIBRATEURS")
    print("=" * 55)

    for (competition, market), values in sorted(data.items()):
        probabilities = values["probabilities"]
        outcomes = values["outcomes"]
        sample_count = len(probabilities)

        if sample_count < MIN_SAMPLES:
            print(
                f"[IGNORÉ] {competition} - {market} : "
                f"{sample_count} données seulement."
            )
            continue

        try:
            calibrator = PlattCalibrator(min_samples=MIN_SAMPLES)
            calibrator.fit(probabilities, outcomes)
            registry.add(competition, market, calibrator)

            print(
                f"[OK] {competition} - {market} : "
                f"{sample_count} données"
            )

        except ValueError as error:
            print(f"[IGNORÉ] {competition} - {market} : {error}")

    if registry.calibrators:
        registry.save(MODEL_DIR)
        print(f"\nRegistre sauvegardé dans : {MODEL_DIR}")
    else:
        print("\nAucun calibrateur n'a pu être entraîné.")

    return registry


# --------------------------------------------------
# PROGRAMME PRINCIPAL
# --------------------------------------------------

def main():
    print("=" * 55)
    print("ENTRAÎNEMENT DES CALIBRATEURS PLATT")
    print("=" * 55)

    engine.RECENT_MATCHES = RECENT_MATCHES
    engine.VENUE_WEIGHT = VENUE_WEIGHT
    engine.GENERAL_WEIGHT = GENERAL_WEIGHT

    with postgres_connection() as connection:
        cursor = connection.cursor()
        matches = load_matches(cursor)

        print(f"\nMatchs historiques disponibles dans Supabase : {len(matches)}")
        print(f"Période : {TRAIN_START} au {TRAIN_END}")
        print(f"Historique utilisé : {RECENT_MATCHES} matchs")
        print(f"Pondération domicile/extérieur : {VENUE_WEIGHT:.0%}")
        print(f"Dossier de sortie : {MODEL_DIR}")

        if not matches:
            print("Aucun match trouvé dans la période.")
            return

        data, processed, skipped = build_training_data(cursor, matches)

    print("\nBILAN DES DONNÉES")
    print("=" * 55)
    print(f"Matchs traités : {processed}")
    print(f"Matchs ignorés : {skipped}")

    registry = train_calibrators(data)
    if registry.calibrators:
        write_provenance_manifest(registry, data, processed, skipped)

    print("\nRÉSULTAT FINAL")
    print("=" * 55)
    print(f"Calibrateurs enregistrés : {len(registry.calibrators)}")
    print(f"Dossier : {MODEL_DIR}")


if __name__ == "__main__":
    main()
