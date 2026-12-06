"""
Évaluation chronologique hors-échantillon du moteur Football Prediction AI.

Ce script :
- reconstruit les probabilités Poisson à la date de chaque match ;
- sépare strictement les périodes train / validation / test ;
- entraîne Platt et Isotonic uniquement sur TRAIN ;
- sélectionne la méthode sur VALIDATION ;
- mesure les performances finales sur TEST, sans réentraîner dessus ;
- compare Poisson brut, Platt, Isotonic et un baseline de fréquence TRAIN ;
- produit des courbes de fiabilité, des intervalles bootstrap et des métriques annuelles ;
- écrit des rapports JSON/CSV dans reports/model_evaluation/.

Important : aucune sauvegarde du registre actif de calibration n'est effectuée.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
import time
from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR))

from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, log_loss

from src.database.postgres import postgres_connection
from src.statistics import prediction_engine as engine


MARKETS = ("over_1.5", "over_2.5", "over_3.5", "btts")
MAX_GOALS = 15
DEFAULT_TRAIN_END = date(2022, 7, 1)
DEFAULT_VALIDATION_END = date(2024, 7, 1)
DEFAULT_TEST_END = date(2026, 7, 1)


def poisson_distribution(lam: float, max_goals: int = MAX_GOALS) -> list[float]:
    """Poisson stable et normalisée."""
    lam = float(lam)
    if not math.isfinite(lam) or lam < 0:
        raise ValueError(f"Lambda invalide : {lam}")
    probabilities = [
        math.exp(-lam) * (lam ** goals) / math.factorial(goals)
        for goals in range(max_goals + 1)
    ]
    total = sum(probabilities)
    if total <= 0 or not math.isfinite(total):
        raise ValueError("Distribution de Poisson invalide.")
    return [value / total for value in probabilities]


def market_probabilities(lambda_home: float, lambda_away: float) -> dict[str, float]:
    home = poisson_distribution(lambda_home)
    away = poisson_distribution(lambda_away)
    totals = [0.0] * (MAX_GOALS * 2 + 1)

    for home_goals, p_home in enumerate(home):
        for away_goals, p_away in enumerate(away):
            totals[home_goals + away_goals] += p_home * p_away

    return {
        "over_1.5": 1.0 - sum(totals[:2]),
        "over_2.5": 1.0 - sum(totals[:3]),
        "over_3.5": 1.0 - sum(totals[:4]),
        "btts": (1.0 - home[0]) * (1.0 - away[0]),
    }


def market_outcomes(home_goals: int, away_goals: int) -> dict[str, int]:
    total = int(home_goals) + int(away_goals)
    return {
        "over_1.5": int(total >= 2),
        "over_2.5": int(total >= 3),
        "over_3.5": int(total >= 4),
        "btts": int(int(home_goals) > 0 and int(away_goals) > 0),
    }


def fit_platt(probabilities: list[float], outcomes: list[int]) -> LogisticRegression:
    if len(probabilities) < 30:
        raise ValueError("Au moins 30 observations sont nécessaires pour Platt.")
    if len(set(outcomes)) < 2:
        raise ValueError("Platt nécessite les deux classes de résultats.")
    clipped = [min(0.9999, max(0.0001, float(p))) for p in probabilities]
    logits = [[math.log(p / (1.0 - p))] for p in clipped]
    model = LogisticRegression(C=1.0, solver="lbfgs", max_iter=1000)
    model.fit(logits, outcomes)
    return model


def predict_platt(model: LogisticRegression, probabilities: list[float]) -> list[float]:
    clipped = [min(0.9999, max(0.0001, float(p))) for p in probabilities]
    logits = [[math.log(p / (1.0 - p))] for p in clipped]
    return [float(p) for p in model.predict_proba(logits)[:, 1]]


def fit_isotonic(probabilities: list[float], outcomes: list[int]) -> IsotonicRegression:
    if len(probabilities) < 100:
        raise ValueError("Au moins 100 observations sont nécessaires pour isotonic.")
    if len(set(outcomes)) < 2:
        raise ValueError("Isotonic nécessite les deux classes de résultats.")
    model = IsotonicRegression(y_min=0.0001, y_max=0.9999, out_of_bounds="clip")
    model.fit(probabilities, outcomes)
    return model


def predict_isotonic(model: IsotonicRegression, probabilities: list[float]) -> list[float]:
    return [float(p) for p in model.predict(probabilities)]


def score_predictions(probabilities: list[float], outcomes: list[int]) -> dict[str, Any]:
    """Métriques probabilistes, sans optimiser de seuil de pari."""
    if not probabilities:
        return {"samples": 0, "brier": None, "log_loss": None, "mean_probability": None, "observed_rate": None}
    clipped = [min(0.9999, max(0.0001, float(p))) for p in probabilities]
    return {
        "samples": len(clipped),
        "brier": float(brier_score_loss(outcomes, clipped)),
        "log_loss": float(log_loss(outcomes, clipped, labels=[0, 1])),
        "mean_probability": float(sum(clipped) / len(clipped)),
        "observed_rate": float(sum(outcomes) / len(outcomes)),
    }


def calibration_bins(probabilities: list[float], outcomes: list[int], bins: int = 10) -> list[dict[str, Any]]:
    result = []
    for index in range(bins):
        lower = index / bins
        upper = (index + 1) / bins
        selected = [
            (p, y) for p, y in zip(probabilities, outcomes)
            if lower <= p < upper or (index == bins - 1 and p == 1.0)
        ]
        if not selected:
            continue
        result.append({
            "bin": f"{lower:.1f}-{upper:.1f}",
            "samples": len(selected),
            "mean_probability": sum(p for p, _ in selected) / len(selected),
            "observed_rate": sum(y for _, y in selected) / len(selected),
        })
    return result


def bootstrap_metric_interval(
    probabilities: list[float],
    outcomes: list[int],
    metric: str,
    *,
    iterations: int = 1000,
    seed: int = 20261206,
) -> dict[str, Any]:
    """IC percentile à 95 % par bootstrap apparié des matchs."""
    import random

    if len(probabilities) != len(outcomes) or len(outcomes) < 2:
        return {"lower": None, "upper": None, "iterations": 0}
    rng = random.Random(seed)
    size = len(outcomes)
    values: list[float] = []
    for _ in range(iterations):
        indices = [rng.randrange(size) for _ in range(size)]
        sample_p = [probabilities[i] for i in indices]
        sample_y = [outcomes[i] for i in indices]
        scores = score_predictions(sample_p, sample_y)
        value = scores.get(metric)
        if value is not None and math.isfinite(value):
            values.append(float(value))
    if not values:
        return {"lower": None, "upper": None, "iterations": 0}
    values.sort()
    low_index = max(0, int(0.025 * (len(values) - 1)))
    high_index = min(len(values) - 1, int(0.975 * (len(values) - 1)))
    return {
        "lower": values[low_index],
        "upper": values[high_index],
        "iterations": len(values),
    }


def bootstrap_metric_difference(
    candidate_p: list[float],
    reference_p: list[float],
    outcomes: list[int],
    metric: str,
    *,
    iterations: int = 1000,
    seed: int = 20261206,
) -> dict[str, Any]:
    """IC à 95 % de candidate - référence, avec rééchantillonnage apparié."""
    import random

    if not (len(candidate_p) == len(reference_p) == len(outcomes)) or len(outcomes) < 2:
        return {"lower": None, "upper": None, "iterations": 0}
    rng = random.Random(seed)
    size = len(outcomes)
    differences: list[float] = []
    for _ in range(iterations):
        indices = [rng.randrange(size) for _ in range(size)]
        sample_y = [outcomes[i] for i in indices]
        candidate = score_predictions([candidate_p[i] for i in indices], sample_y)[metric]
        reference = score_predictions([reference_p[i] for i in indices], sample_y)[metric]
        if candidate is not None and reference is not None:
            differences.append(float(candidate - reference))
    if not differences:
        return {"lower": None, "upper": None, "iterations": 0}
    differences.sort()
    low_index = max(0, int(0.025 * (len(differences) - 1)))
    high_index = min(len(differences) - 1, int(0.975 * (len(differences) - 1)))
    return {
        "lower": differences[low_index],
        "upper": differences[high_index],
        "iterations": len(differences),
        "interpretation": "candidate_minus_raw; negative_is_better",
    }


def evaluate_model_detail(
    probabilities: list[float],
    outcomes: list[int],
    *,
    bootstrap_iterations: int = 1000,
    seed: int = 20261206,
) -> dict[str, Any]:
    metrics = score_predictions(probabilities, outcomes)
    return {
        **metrics,
        "brier_ci95": bootstrap_metric_interval(
            probabilities, outcomes, "brier", iterations=bootstrap_iterations, seed=seed
        ),
        "log_loss_ci95": bootstrap_metric_interval(
            probabilities, outcomes, "log_loss", iterations=bootstrap_iterations, seed=seed + 1
        ),
        "reliability_bins": calibration_bins(probabilities, outcomes, bins=10),
    }


def yearly_metrics(
    rows: list[dict[str, Any]], market: str, probability_key: str,
    competition: str,
) -> dict[str, Any]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        if row["competition"] == competition:
            grouped[row["match_date"][:4]].append(row)
    result: dict[str, Any] = {}
    for year, year_rows in sorted(grouped.items()):
        probabilities = [float(r["probabilities"][market]) for r in year_rows]
        outcomes = [int(r["outcomes"][market]) for r in year_rows]
        result[year] = score_predictions(probabilities, outcomes)
    return result


def load_finished_matches(cursor, start: date, end: date) -> list[tuple]:
    cursor.execute(
        """
        SELECT id, competition, match_date, home_team_id, away_team_id,
               home_goals, away_goals
        FROM public.matches
        WHERE match_date >= %s AND match_date < %s
          AND home_goals IS NOT NULL AND away_goals IS NOT NULL
        ORDER BY match_date ASC, id ASC
        """,
        (start, end),
    )
    return cursor.fetchall()


def load_checkpoint(checkpoint_path: Path, config: dict[str, str]) -> tuple[dict[int, dict[str, Any]], dict[str, int]]:
    """Charge les résultats déjà calculés pour permettre une reprise sans doublons."""
    completed: dict[int, dict[str, Any]] = {}
    skipped: dict[str, int] = defaultdict(int)

    if not checkpoint_path.exists():
        with checkpoint_path.open("w", encoding="utf-8") as handle:
            handle.write(json.dumps({"_meta": config}, ensure_ascii=False) + "\n")
        return completed, dict(skipped)

    with checkpoint_path.open("r", encoding="utf-8") as handle:
        first_line = handle.readline()
        if not first_line:
            raise RuntimeError(f"Checkpoint vide ou incomplet : {checkpoint_path}")
        metadata = json.loads(first_line).get("_meta")
        if metadata != config:
            raise RuntimeError(
                "Le checkpoint existant correspond à d'autres dates/options. "
                f"Conserve-le et relance avec un autre --output-dir : {checkpoint_path}"
            )
        for line in handle:
            if not line.strip():
                continue
            record = json.loads(line)
            match_id = int(record["match_id"])
            completed[match_id] = record
            if record.get("status") == "skipped":
                skipped[record.get("error_type", "UnknownError")] += 1

    return completed, dict(skipped)


def append_checkpoint(checkpoint_path: Path, record: dict[str, Any]) -> None:
    """Écrit immédiatement un résultat pour ne pas le perdre en cas de coupure."""
    with checkpoint_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        handle.flush()


def build_dataset(
    matches: list[tuple],
    checkpoint_path: Path,
    checkpoint_config: dict[str, str],
    progress_every: int = 500,
    batch_size: int = 200,
    max_retries: int = 5,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """
    Calcule les prévisions par lots, avec reconnexion et reprise locale.

    Un checkpoint JSONL est écrit après chaque match traité. Une coupure
    PostgreSQL ne fait donc perdre que le match en cours, qui est réessayé.
    """
    import psycopg

    completed, skipped = load_checkpoint(checkpoint_path, checkpoint_config)
    engine.RECENT_MATCHES = 20
    engine.VENUE_WEIGHT = 0.60
    engine.GENERAL_WEIGHT = 0.40

    total = len(matches)
    for batch_start in range(0, total, batch_size):
        batch_end = min(batch_start + batch_size, total)
        index = batch_start

        while index < batch_end:
            match = matches[index]
            match_id = int(match[0])
            if match_id in completed:
                index += 1
                continue

            retry_count = 0
            while True:
                try:
                    with postgres_connection() as connection:
                        with connection.cursor() as cursor:
                            while index < batch_end:
                                match = matches[index]
                                match_id, competition, match_date, home_id, away_id, home_goals, away_goals = match
                                match_id = int(match_id)

                                if match_id in completed:
                                    index += 1
                                    continue

                                try:
                                    prediction = engine.predict_expected_goals(
                                        cursor, home_id, away_id, competition, as_of_date=match_date
                                    )
                                    probabilities = market_probabilities(
                                        prediction["lambda_home"], prediction["lambda_away"]
                                    )
                                    outcomes = market_outcomes(home_goals, away_goals)
                                    period_date = match_date.date() if isinstance(match_date, datetime) else match_date
                                    record = {
                                        "status": "ok",
                                        "match_id": match_id,
                                        "competition": str(competition),
                                        "match_date": period_date.isoformat(),
                                        "probabilities": probabilities,
                                        "outcomes": outcomes,
                                    }
                                except (ValueError, KeyError, TypeError, ZeroDivisionError, OverflowError) as error:
                                    record = {
                                        "status": "skipped",
                                        "match_id": match_id,
                                        "error_type": type(error).__name__,
                                        "reason": str(error),
                                    }
                                    skipped[type(error).__name__] = skipped.get(type(error).__name__, 0) + 1

                                append_checkpoint(checkpoint_path, record)
                                completed[match_id] = record
                                index += 1

                                if progress_every and index % progress_every == 0:
                                    valid_count = sum(1 for item in completed.values() if item.get("status") == "ok")
                                    print(
                                        f"Progression : {index}/{total} | "
                                        f"Prévisions valides : {valid_count} | "
                                        f"Checkpoint : {checkpoint_path.name}"
                                    )
                    # La connexion est volontairement renouvelée à chaque lot.
                    break

                except (psycopg.OperationalError, psycopg.InterfaceError) as error:
                    retry_count += 1
                    if retry_count > max_retries:
                        raise RuntimeError(
                            f"Connexion Supabase interrompue au match {match_id} "
                            f"après {max_retries} tentatives. Les résultats précédents "
                            f"sont conservés dans {checkpoint_path}."
                        ) from error
                    delay = min(2 ** (retry_count - 1), 10)
                    print(
                        f"[RECONNEXION] Match {match_id} : connexion interrompue. "
                        f"Nouvelle tentative {retry_count}/{max_retries} dans {delay}s..."
                    )
                    time.sleep(delay)

        print(f"[LOT TERMINÉ] {batch_end}/{total} matchs parcourus.")

    rows = [record for record in completed.values() if record.get("status") == "ok"]
    return rows, dict(skipped)

def select_calibrator(train_p: list[float], train_y: list[int],
                      validation_p: list[float], validation_y: list[int]) -> tuple[str, Any, dict[str, Any]]:
    """
    Ajuste les modèles sur TRAIN puis sélectionne sur VALIDATION.
    La validation sert à choisir une méthode et son seuil de volume minimum.
    """
    candidates: list[tuple[str, Any, list[float]]] = [("raw_poisson", None, validation_p)]
    metrics = {
        "raw_poisson": score_predictions(validation_p, validation_y)
    }

    # Platt est évalué sur l'ensemble d'entraînement lorsqu'il est possible.
    try:
        platt_model = fit_platt(train_p, train_y)
        platt_validation = predict_platt(platt_model, validation_p)
        metrics["platt"] = score_predictions(platt_validation, validation_y)
        candidates.append(("platt", platt_model, platt_validation))
    except ValueError as error:
        print(f"[INFO] Candidat platt ignoré : {error}")

    # Isotonic est plus flexible et a besoin d'un volume d'apprentissage supérieur.
    # Il est évaluable que si le volume train est suffisamment grand.
    try:
        isotonic_model = fit_isotonic(train_p, train_y)
        isotonic_validation = predict_isotonic(isotonic_model, validation_p)
        metrics["isotonic"] = score_predictions(isotonic_validation, validation_y)
        candidates.append(("isotonic", isotonic_model, isotonic_validation))
    except ValueError as error:
        print(f"[INFO] Candidat isotonic ignoré : {error}")

    eligible = [(name, model, predictions) for name, model, predictions in candidates
                if metrics[name]["samples"] > 0 and metrics[name]["brier"] is not None]
    chosen_name, chosen_model, _ = min(
        eligible,
        key=lambda item: (metrics[item[0]]["brier"], metrics[item[0]]["log_loss"])
    )
    return chosen_name, chosen_model, metrics


def main() -> None:
    parser = argparse.ArgumentParser(description="Évaluation ML chronologique indépendante.")
    parser.add_argument("--train-end", type=date.fromisoformat, default=DEFAULT_TRAIN_END)
    parser.add_argument("--validation-end", type=date.fromisoformat, default=DEFAULT_VALIDATION_END)
    parser.add_argument("--test-end", type=date.fromisoformat, default=DEFAULT_TEST_END)
    parser.add_argument("--start", type=date.fromisoformat, default=date(2016, 7, 1))
    parser.add_argument("--output-dir", type=Path, default=ROOT_DIR / "reports" / "model_evaluation")
    args = parser.parse_args()

    if not (args.start < args.train_end < args.validation_end < args.test_end):
        parser.error("Les dates doivent respecter start < train-end < validation-end < test-end.")

    args.output_dir.mkdir(parents=True, exist_ok=True)
    print("ÉVALUATION CHRONOLOGIQUE — AUCUNE MODIFICATION DES MODÈLES ACTIFS")
    print(f"Train : {args.start} → {args.train_end} (borne exclue)")
    print(f"Validation : {args.train_end} → {args.validation_end} (borne exclue)")
    print(f"Test : {args.validation_end} → {args.test_end} (borne exclue)")

    with postgres_connection() as connection:
        with connection.cursor() as cursor:
            matches = load_finished_matches(cursor, args.start, args.test_end)
    print(f"Matchs terminés chargés : {len(matches)}")

    checkpoint_path = args.output_dir / "chronological_evaluation.checkpoint.jsonl"
    checkpoint_config = {
        "start": args.start.isoformat(),
        "train_end": args.train_end.isoformat(),
        "validation_end": args.validation_end.isoformat(),
        "test_end": args.test_end.isoformat(),
        "batch_size": "200",
        "engine_recent_matches": "20",
        "engine_venue_weight": "0.60",
        "engine_general_weight": "0.40",
    }
    dataset, skipped = build_dataset(
        matches,
        checkpoint_path=checkpoint_path,
        checkpoint_config=checkpoint_config,
    )

    train_rows = [r for r in dataset if r["match_date"] < args.train_end.isoformat()]
    validation_rows = [r for r in dataset if args.train_end.isoformat() <= r["match_date"] < args.validation_end.isoformat()]
    test_rows = [r for r in dataset if args.validation_end.isoformat() <= r["match_date"] < args.test_end.isoformat()]

    print(f"Prévisions valides — train: {len(train_rows)}, validation: {len(validation_rows)}, test: {len(test_rows)}")
    if not train_rows or not validation_rows or not test_rows:
        raise RuntimeError("Une des périodes est vide après filtrage de l'historique insuffisant.")

    report: dict[str, Any] = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "periods": {
            "train": {"start": args.start.isoformat(), "end_exclusive": args.train_end.isoformat(), "matches": len(train_rows)},
            "validation": {"start": args.train_end.isoformat(), "end_exclusive": args.validation_end.isoformat(), "matches": len(validation_rows)},
            "test": {"start": args.validation_end.isoformat(), "end_exclusive": args.test_end.isoformat(), "matches": len(test_rows)},
        },
        "skipped": skipped,
        "markets": {},
        "selection_policy": "Brier score minimum on validation; test is untouched until final scoring.",
        "production_registry_modified": False,
    }
    csv_rows: list[dict[str, Any]] = []

    for competition in sorted({r["competition"] for r in dataset}):
        report["markets"][competition] = {}
        for market in MARKETS:
            train_p = [r["probabilities"][market] for r in train_rows if r["competition"] == competition]
            train_y = [r["outcomes"][market] for r in train_rows if r["competition"] == competition]
            val_p = [r["probabilities"][market] for r in validation_rows if r["competition"] == competition]
            val_y = [r["outcomes"][market] for r in validation_rows if r["competition"] == competition]
            test_p = [r["probabilities"][market] for r in test_rows if r["competition"] == competition]
            test_y = [r["outcomes"][market] for r in test_rows if r["competition"] == competition]

            if not train_p or not val_p or not test_p:
                report["markets"][competition][market] = {"status": "insufficient_period_data"}
                continue

            selected_name, selected_model, validation_metrics = select_calibrator(
                train_p, train_y, val_p, val_y
            )
            if selected_name == "platt":
                test_selected = predict_platt(selected_model, test_p)
            elif selected_name == "isotonic":
                test_selected = predict_isotonic(selected_model, test_p)
            else:
                test_selected = test_p

            raw_test_metrics = score_predictions(test_p, test_y)

            # Les trois méthodes sont toujours évaluées indépendamment sur TEST.
            # Aucun modèle n'est ajusté sur validation ou test.
            try:
                platt_model = fit_platt(train_p, train_y)
                test_platt = predict_platt(platt_model, test_p)
            except ValueError as error:
                test_platt = None
                platt_error = str(error)
            else:
                platt_error = None

            try:
                isotonic_model = fit_isotonic(train_p, train_y)
                test_isotonic = predict_isotonic(isotonic_model, test_p)
            except ValueError as error:
                test_isotonic = None
                isotonic_error = str(error)
            else:
                isotonic_error = None

            selected_probabilities = {
                "raw_poisson": test_p,
                "platt": test_platt,
                "isotonic": test_isotonic,
            }.get(selected_name)
            if selected_probabilities is None:
                selected_probabilities = test_selected

            baseline_rate = sum(train_y) / len(train_y)
            baseline_p = [baseline_rate] * len(test_y)

            model_probabilities = {
                "raw_poisson": test_p,
                "platt": test_platt,
                "isotonic": test_isotonic,
                "train_base_rate": baseline_p,
            }
            test_details: dict[str, Any] = {}
            for model_index, (model_name, model_p) in enumerate(model_probabilities.items()):
                if model_p is None:
                    error = platt_error if model_name == "platt" else isotonic_error
                    test_details[model_name] = {"status": "unavailable", "reason": error}
                    continue
                test_details[model_name] = {
                    "status": "ok",
                    **evaluate_model_detail(
                        model_p, test_y, bootstrap_iterations=1000,
                        seed=20261206 + model_index * 100 + len(test_y),
                    ),
                }
                if model_name != "raw_poisson":
                    test_details[model_name]["difference_vs_raw"] = {
                        "brier_ci95": bootstrap_metric_difference(
                            model_p, test_p, test_y, "brier",
                            iterations=1000, seed=20261206 + model_index * 100 + 11,
                        ),
                        "log_loss_ci95": bootstrap_metric_difference(
                            model_p, test_p, test_y, "log_loss",
                            iterations=1000, seed=20261206 + model_index * 100 + 12,
                        ),
                    }

            selected_test_metrics = score_predictions(selected_probabilities, test_y)
            yearly_test: dict[str, Any] = {}
            competition_test_rows = [
                row for row in test_rows if row["competition"] == competition
            ]
            for year in sorted({row["match_date"][:4] for row in competition_test_rows}):
                year_rows = [
                    row for row in competition_test_rows if row["match_date"][:4] == year
                ]
                year_outcomes = [int(row["outcomes"][market]) for row in year_rows]
                yearly_test[year] = {"samples": len(year_rows)}
                for model_name, model_p in model_probabilities.items():
                    if model_p is None:
                        continue
                    year_probabilities = [
                        float(model_p[competition_test_rows.index(row)]) for row in year_rows
                    ]
                    yearly_test[year][model_name] = score_predictions(
                        year_probabilities, year_outcomes
                    )

            report["markets"][competition][market] = {
                "status": "ok",
                "train_samples": len(train_p),
                "validation_samples": len(val_p),
                "test_samples": len(test_p),
                "selected_on_validation": selected_name,
                "validation_metrics": validation_metrics,
                "train_base_rate": baseline_rate,
                "test": test_details,
                "yearly_test": yearly_test,
            }
            for model_name, model_p in model_probabilities.items():
                if model_p is None:
                    continue
                metrics = score_predictions(model_p, test_y)
                csv_rows.append({
                    "competition": competition,
                    "market": market,
                    "model": model_name,
                    "selected_on_validation": selected_name,
                    **metrics,
                })
            print(
                f"{competition} | {market} | choisi(validation)={selected_name} | "
                f"test Brier brut={raw_test_metrics['brier']:.4f} | "
                f"test Brier Platt={score_predictions(test_platt, test_y)['brier']:.4f}"
                if test_platt is not None else
                f"{competition} | {market} | choisi(validation)={selected_name} | "
                f"test Brier brut={raw_test_metrics['brier']:.4f} | Platt indisponible"
            )

    json_path = args.output_dir / "chronological_evaluation.json"
    csv_path = args.output_dir / "chronological_evaluation.csv"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    if csv_rows:
        with csv_path.open("w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(csv_rows[0].keys()))
            writer.writeheader()
            writer.writerows(csv_rows)

    print("\nÉVALUATION TERMINÉE")
    print(f"Rapport JSON : {json_path}")
    print(f"Rapport CSV : {csv_path}")
    print("Le registre actif models/calibrators/registry.joblib n'a pas été modifié.")


if __name__ == "__main__":
    main()
