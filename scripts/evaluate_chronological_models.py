"""
Évaluation chronologique hors-échantillon du moteur Football Prediction AI.

Ce script :
- reconstruit les probabilités Poisson à la date de chaque match ;
- sépare strictement les périodes train / validation / test ;
- entraîne un calibrateur Platt uniquement sur TRAIN ;
- sélectionne le seuil minimal de données sur VALIDATION ;
- mesure les performances finales sur TEST, sans réentraîner dessus ;
- compare Poisson brut, Platt standard et Platt retenu ;
- écrit des rapports JSON/CSV dans reports/model_evaluation/.

Important : aucune sauvegarde du registre actif de calibration n'est effectuée.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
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


def build_dataset(cursor, matches: list[tuple], progress_every: int = 500) -> tuple[list[dict[str, Any]], dict[str, int]]:
    rows: list[dict[str, Any]] = []
    skipped: dict[str, int] = defaultdict(int)
    engine.RECENT_MATCHES = 20
    engine.VENUE_WEIGHT = 0.60
    engine.GENERAL_WEIGHT = 0.40

    for index, match in enumerate(matches, start=1):
        match_id, competition, match_date, home_id, away_id, home_goals, away_goals = match
        try:
            # La prédiction est calculée strictement avant la date du match évalué.
            prediction = engine.predict_expected_goals(
                cursor, home_id, away_id, competition, as_of_date=match_date
            )
            probabilities = market_probabilities(
                prediction["lambda_home"], prediction["lambda_away"]
            )
            outcomes = market_outcomes(home_goals, away_goals)
            period_date = match_date.date() if isinstance(match_date, datetime) else match_date
            rows.append({
                "match_id": int(match_id),
                "competition": str(competition),
                "match_date": period_date.isoformat(),
                "probabilities": probabilities,
                "outcomes": outcomes,
            })
        except (ValueError, KeyError, TypeError, ZeroDivisionError, OverflowError) as error:
            skipped[type(error).__name__] += 1

        if progress_every and index % progress_every == 0:
            print(f"Progression : {index}/{len(matches)} | Prévisions valides : {len(rows)}")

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
            dataset, skipped = build_dataset(cursor, matches)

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
            selected_test_metrics = score_predictions(test_selected, test_y)

            # Le candidat Platt a lui aussi été ajusté uniquement sur TRAIN.
            if selected_name == "platt":
                platt_test_metrics = selected_test_metrics
            else:
                try:
                    platt_model = fit_platt(train_p, train_y)
                    test_platt = predict_platt(platt_model, test_p)
                    platt_test_metrics = score_predictions(test_platt, test_y)
                except ValueError as error:
                    platt_test_metrics = {"status": "unavailable", "reason": str(error)}
            report["markets"][competition][market] = {
                "status": "ok",
                "train_samples": len(train_p),
                "validation_samples": len(val_p),
                "test_samples": len(test_p),
                "selected_on_validation": selected_name,
                "validation_metrics": validation_metrics,
                "test": {
                    "raw_poisson": raw_test_metrics,
                    "platt": platt_test_metrics,
                    "selected": selected_test_metrics,
                    "selected_calibration_bins": calibration_bins(test_selected, test_y),
                },
            }
            for model_name, metrics in (
                ("raw_poisson", raw_test_metrics),
                ("platt", platt_test_metrics),
                ("selected", selected_test_metrics),
            ):
                csv_rows.append({
                    "competition": competition,
                    "market": market,
                    "model": model_name,
                    "selected_on_validation": selected_name,
                    **metrics,
                })
            print(
                f"{competition} | {market} | choisi={selected_name} | "
                f"test Brier brut={raw_test_metrics['brier']:.4f} | "
                f"test Brier choisi={selected_test_metrics['brier']:.4f}"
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
