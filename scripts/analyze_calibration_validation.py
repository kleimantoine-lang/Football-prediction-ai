"""Audit complet hors-échantillon de la calibration des marchés de buts.

Compare le Poisson brut au registre actif sur la saison 2025-26.
Le bootstrap est apparié au niveau du match (les quatre marchés d'un même
match restent ensemble). Les courbes utilisent dix classes de largeur égale.

Sécurité :
- transaction PostgreSQL READ ONLY ;
- aucune requête API ;
- aucun entraînement, sauvegarde ou remplacement de modèle ;
- seuls des rapports locaux JSON/CSV sont écrits.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import random
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

import numpy as np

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
VERSIONS = ("Brut", "Actif")
VERSION_KEYS = {"Brut": "raw", "Actif": "active"}
ACTIVE_DIR = ROOT_DIR / "models" / "calibrators"
BOOTSTRAP_REPLICATES = 10_000
BOOTSTRAP_SEED = 20261220
BOOTSTRAP_BATCH_SIZE = 200
RELIABILITY_BINS = 10
EPSILON = 1e-12
SKIPPABLE_ERRORS = (ValueError, KeyError, TypeError, ZeroDivisionError)


def actual_outcomes(home_goals, away_goals):
    total = home_goals + away_goals
    return {
        "over_1.5": int(total >= 2),
        "over_2.5": int(total >= 3),
        "over_3.5": int(total >= 4),
        "btts": int(home_goals >= 1 and away_goals >= 1),
    }


def clipped_probability(value):
    value = float(value)
    if not math.isfinite(value):
        raise ValueError(f"Probabilité non finie : {value!r}")
    if value < -EPSILON or value > 1 + EPSILON:
        raise ValueError(f"Probabilité hors [0, 1] : {value!r}")
    return min(1.0 - EPSILON, max(EPSILON, value))


def score_probabilities(probabilities, outcomes):
    """Retourne Brier et Log Loss pour deux séquences appariées."""
    if len(probabilities) != len(outcomes) or not probabilities:
        raise ValueError("Les probabilités et résultats doivent être non vides et alignés.")
    p = np.asarray([clipped_probability(value) for value in probabilities], dtype=float)
    y = np.asarray(outcomes, dtype=float)
    if not np.all(np.isin(y, (0.0, 1.0))):
        raise ValueError("Les résultats doivent être binaires (0 ou 1).")
    return {
        "n": int(len(p)),
        "brier": float(np.mean((p - y) ** 2)),
        "log_loss": float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p))),
    }


def reliability_curve(probabilities, outcomes, bins=RELIABILITY_BINS):
    """Courbe de fiabilité en classes de largeur égale, avec ECE/MCE."""
    if bins < 2:
        raise ValueError("Il faut au moins deux classes.")
    if len(probabilities) != len(outcomes) or not probabilities:
        raise ValueError("Les probabilités et résultats doivent être non vides et alignés.")

    p = np.asarray([clipped_probability(value) for value in probabilities], dtype=float)
    y = np.asarray(outcomes, dtype=float)
    if not np.all(np.isin(y, (0.0, 1.0))):
        raise ValueError("Les résultats doivent être binaires (0 ou 1).")

    indexes = np.minimum((p * bins).astype(int), bins - 1)
    rows = []
    weighted_gap = 0.0
    max_gap = 0.0

    for bin_index in range(bins):
        mask = indexes == bin_index
        count = int(mask.sum())
        if not count:
            continue
        mean_predicted = float(p[mask].mean())
        observed_rate = float(y[mask].mean())
        gap = abs(mean_predicted - observed_rate)
        weighted_gap += (count / len(p)) * gap
        max_gap = max(max_gap, gap)
        rows.append({
            "bin": bin_index,
            "lower": bin_index / bins,
            "upper": (bin_index + 1) / bins,
            "n": count,
            "mean_predicted": mean_predicted,
            "observed_rate": observed_rate,
            "absolute_gap": gap,
        })

    return {
        "n": int(len(p)),
        "ece": float(weighted_gap),
        "mce": float(max_gap),
        "bins": rows,
    }


def bootstrap_matrix_ci(differences, rng, replicates=BOOTSTRAP_REPLICATES,
                        batch_size=BOOTSTRAP_BATCH_SIZE):
    """Bootstrap apparié par match ; chaque ligne conserve tous les marchés."""
    values = np.asarray(differences, dtype=float)
    if values.ndim == 1:
        values = values.reshape(-1, 1)
    if values.ndim != 2 or values.shape[0] == 0:
        raise ValueError("Le bootstrap nécessite une matrice de différences appariées.")

    n_matches, n_metrics = values.shape
    observed = values.mean(axis=0)
    if n_matches < 2:
        return [{
            "n": int(n_matches), "mean": float(observed[index]),
            "ci_low": None, "ci_high": None,
            "replicates_positive": None, "identical": False,
            "insufficient": True,
        } for index in range(n_metrics)]

    identical = np.all(np.abs(values) <= 1e-15, axis=0)
    samples = np.empty((replicates, n_metrics), dtype=float)
    offset = 0
    while offset < replicates:
        size = min(batch_size, replicates - offset)
        # Un même tirage de matchs est utilisé simultanément pour chaque marché.
        indexes = rng.integers(0, n_matches, size=(size, n_matches))
        samples[offset:offset + size] = values[indexes].mean(axis=1)
        offset += size

    results = []
    for metric_index in range(n_metrics):
        if identical[metric_index]:
            results.append({
                "n": int(n_matches), "mean": 0.0, "ci_low": 0.0,
                "ci_high": 0.0, "replicates_positive": None,
                "identical": True, "insufficient": False,
            })
            continue
        low, high = np.quantile(samples[:, metric_index], [0.025, 0.975])
        results.append({
            "n": int(n_matches),
            "mean": float(observed[metric_index]),
            "ci_low": float(low),
            "ci_high": float(high),
            "replicates_positive": float(
                np.mean(samples[:, metric_index] > 0)
            ),
            "identical": False,
            "insufficient": False,
        })
    return results


def bootstrap_mean_ci(differences, rng, replicates=BOOTSTRAP_REPLICATES,
                      batch_size=BOOTSTRAP_BATCH_SIZE):
    """Compatibilité et test univarié du bootstrap apparié."""
    return bootstrap_matrix_ci(
        differences, rng, replicates=replicates, batch_size=batch_size
    )[0]

def _loss_differences(records, market, metric):
    raw_losses = []
    active_losses = []
    outcomes = []
    for record in records:
        outcome = record["outcomes"][market]
        raw_p = clipped_probability(record["raw"][market])
        active_p = clipped_probability(record["active"][market])
        if metric == "brier":
            raw_loss = (raw_p - outcome) ** 2
            active_loss = (active_p - outcome) ** 2
        elif metric == "log_loss":
            raw_loss = -(
                outcome * math.log(raw_p) + (1 - outcome) * math.log(1 - raw_p)
            )
            active_loss = -(
                outcome * math.log(active_p) + (1 - outcome) * math.log(1 - active_p)
            )
        else:
            raise ValueError(f"Métrique inconnue : {metric}")
        raw_losses.append(raw_loss)
        active_losses.append(active_loss)
        outcomes.append(outcome)
    return np.asarray(raw_losses) - np.asarray(active_losses)


def summarize_group(records, rng):
    summary = {"n_matches": len(records), "markets": {}}
    if not records:
        return summary
    for market in MARKETS:
        outcomes = [record["outcomes"][market] for record in records]
        market_result = {}
        for version in VERSIONS:
            probabilities = [record[VERSION_KEYS[version]][market] for record in records]
            market_result[version] = score_probabilities(probabilities, outcomes)

        summary["markets"][market] = market_result

    # Un même échantillonnage de matchs est partagé entre les quatre marchés.
    brier_matrix = np.column_stack([
        _loss_differences(records, market, "brier") for market in MARKETS
    ])
    log_loss_matrix = np.column_stack([
        _loss_differences(records, market, "log_loss") for market in MARKETS
    ])
    brier_intervals = bootstrap_matrix_ci(brier_matrix, rng)
    log_loss_intervals = bootstrap_matrix_ci(log_loss_matrix, rng)
    for index, market in enumerate(MARKETS):
        summary["markets"][market]["bootstrap_brier_gain"] = brier_intervals[index]
        summary["markets"][market]["bootstrap_log_loss_gain"] = log_loss_intervals[index]
    return summary


def _registry_load():
    path = ACTIVE_DIR / "registry.joblib"
    if not path.is_file():
        raise FileNotFoundError(f"Registre actif introuvable : {path}")
    registry = CalibrationRegistry()
    registry.load_all(ACTIVE_DIR)
    return registry


def evaluate_matches():
    engine.RECENT_MATCHES = RECENT_MATCHES
    engine.VENUE_WEIGHT = VENUE_WEIGHT
    engine.GENERAL_WEIGHT = GENERAL_WEIGHT
    registry = _registry_load()

    records = []
    skipped = []
    total_matches = 0
    engine.RECENT_MATCHES = RECENT_MATCHES

    with postgres_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION READ ONLY")
            cursor.execute(
                """
                SELECT m.id, m.competition, m.match_date,
                       m.home_team_id, m.away_team_id, m.home_goals, m.away_goals,
                       home.name AS home_team_name, away.name AS away_team_name
                FROM public.matches AS m
                LEFT JOIN public.teams AS home ON home.id = m.home_team_id
                LEFT JOIN public.teams AS away ON away.id = m.away_team_id
                WHERE m.match_date >= %s AND m.match_date < %s
                  AND m.home_goals IS NOT NULL AND m.away_goals IS NOT NULL
                ORDER BY m.match_date ASC, m.id ASC
                """,
                (TEST_START, TEST_END),
            )
            matches = cursor.fetchall()
            total_matches = len(matches)
            print(f"Matchs terminés disponibles : {total_matches}")

            for index, match in enumerate(matches, start=1):
                (match_id, competition, match_date, home_id, away_id,
                 home_goals, away_goals, home_name, away_name) = match
                try:
                    prediction = engine.predict_expected_goals(
                        cursor, home_id, away_id, competition,
                        as_of_date=match_date,
                    )
                    raw = calculate_market_probabilities(
                        prediction["lambda_home"], prediction["lambda_away"]
                    )
                    outcomes = actual_outcomes(home_goals, away_goals)
                    active = {
                        market: registry.predict(competition, market, raw[market])
                        for market in MARKETS
                    }
                    # Valider explicitement les probabilités avant de les stocker.
                    raw = {market: clipped_probability(raw[market]) for market in MARKETS}
                    active = {
                        market: clipped_probability(active[market]) for market in MARKETS
                    }
                    records.append({
                        "match_id": int(match_id),
                        "competition": str(competition),
                        "match_date": str(match_date),
                        "raw": raw,
                        "active": active,
                        "outcomes": outcomes,
                    })
                except SKIPPABLE_ERRORS as error:
                    skipped.append({
                        "match_id": int(match_id),
                        "competition": str(competition),
                        "match_date": str(match_date),
                        "home_team_id": int(home_id),
                        "away_team_id": int(away_id),
                        "home_team_name": home_name,
                        "away_team_name": away_name,
                        "error_type": type(error).__name__,
                        "reason": str(error),
                    })

                if index % 250 == 0:
                    print(f"Progression : {index}/{total_matches}")

    return registry, total_matches, records, skipped


def build_report(registry, total_matches, records, skipped):
    rng = np.random.default_rng(BOOTSTRAP_SEED)
    by_competition = defaultdict(list)
    for record in records:
        by_competition[record["competition"]].append(record)

    groups = {"TOUS": records}
    groups.update({key: value for key, value in sorted(by_competition.items())})
    summaries = {
        label: summarize_group(group_records, rng)
        for label, group_records in groups.items()
    }

    curves = {}
    ece_by_competition = {}
    for market in MARKETS:
        curves[market] = {}
        for version in VERSIONS:
            curves[market][version] = reliability_curve(
                [record[VERSION_KEYS[version]][market] for record in records],
                [record["outcomes"][market] for record in records],
            )
        ece_by_competition[market] = {}
        for competition, group_records in sorted(by_competition.items()):
            ece_by_competition[market][competition] = {}
            for version in VERSIONS:
                curve = reliability_curve(
                    [record[VERSION_KEYS[version]][market] for record in group_records],
                    [record["outcomes"][market] for record in group_records],
                )
                ece_by_competition[market][competition][version] = {
                    "n": curve["n"], "ece": curve["ece"], "mce": curve["mce"],
                }

    calibrator_keys = {
        (str(competition).strip(), str(market).strip().lower())
        for competition, market in registry.calibrators
    }
    expected_keys = {
        (competition, market)
        for competition in by_competition
        for market in MARKETS
    }
    missing_keys = sorted(expected_keys - calibrator_keys)

    reason_counts = Counter(
        (item["competition"], item["error_type"], item["reason"])
        for item in skipped
    )
    return {
        "metadata": {
            "test_start_inclusive": TEST_START,
            "test_end_exclusive": TEST_END,
            "training_end_exclusive": "2025-07-01",
            "recent_matches": RECENT_MATCHES,
            "venue_weight": VENUE_WEIGHT,
            "general_weight": GENERAL_WEIGHT,
            "markets": list(MARKETS),
            "bootstrap_replicates": BOOTSTRAP_REPLICATES,
            "bootstrap_seed": BOOTSTRAP_SEED,
            "reliability_bins": RELIABILITY_BINS,
            "database_transaction": "READ ONLY",
            "models_modified": False,
            "api_calls": 0,
        },
        "counts": {
            "source_matches": total_matches,
            "evaluated_matches": len(records),
            "skipped_matches": len(skipped),
            "coverage": (len(records) / total_matches) if total_matches else 0.0,
            "calibrators_loaded": len(registry.calibrators),
            "missing_competition_market_calibrators": [
                {"competition": key[0], "market": key[1]} for key in missing_keys
            ],
        },
        "metrics_and_bootstrap": summaries,
        "reliability_curves_all_competitions": curves,
        "ece_by_competition": ece_by_competition,
        "skipped_reason_counts": [
            {
                "competition": key[0], "error_type": key[1],
                "reason": key[2], "count": count,
            }
            for key, count in sorted(reason_counts.items())
        ],
        "skipped_matches": skipped,
    }


def print_report(report):
    counts = report["counts"]
    print("\n" + "=" * 84)
    print("AUDIT HORS ÉCHANTILLON — POISSON BRUT VS CALIBRATEUR ACTIF")
    print("=" * 84)
    print(f"Période : {TEST_START} à {TEST_END} (fin exclue)")
    print(f"Matchs : {counts['evaluated_matches']}/{counts['source_matches']} "
          f"({counts['coverage']:.2%}) | ignorés : {counts['skipped_matches']}")
    print(f"Calibrateurs chargés : {counts['calibrators_loaded']}")
    if counts["missing_competition_market_calibrators"]:
        print("ATTENTION — calibrateurs manquants :")
        for item in counts["missing_competition_market_calibrators"]:
            print(f"  - {item['competition']} / {item['market']}")
    else:
        print("Tous les couples compétition/marché évalués ont un calibrateur.")

    print("\nBOOTSTRAP APPARIÉ — gain = perte Brut - perte Actif (positif = Actif meilleur)")
    print(f"Réplications : {BOOTSTRAP_REPLICATES:,} | seed : {BOOTSTRAP_SEED}")
    for group, summary in report["metrics_and_bootstrap"].items():
        print(f"\n### {group} (N={summary['n_matches']})")
        for market in MARKETS:
            if market not in summary["markets"]:
                print(f"  {market}: aucune donnée")
                continue
            values = summary["markets"][market]
            raw = values["Brut"]
            active = values["Actif"]
            ci = values["bootstrap_brier_gain"]
            log_ci = values["bootstrap_log_loss_gain"]
            if ci["identical"]:
                interval = "IC95% [0, 0] (identique)"
            elif ci.get("insufficient"):
                interval = "IC95% indisponible (N<2)"
            else:
                interval = f"IC95% [{ci['ci_low']:+.6f}, {ci['ci_high']:+.6f}]"
            log_interval = (
                "IC95% LL indisponible (N<2)"
                if log_ci.get("insufficient")
                else f"IC95% LL [{log_ci['ci_low']:+.6f}, {log_ci['ci_high']:+.6f}]"
            )
            print(
                f"  {market:<9} Brier {raw['brier']:.5f} -> {active['brier']:.5f} "
                f"| gain {ci['mean']:+.6f} {interval} "
                f"| LogLoss {raw['log_loss']:.5f} -> {active['log_loss']:.5f} "
                f"| {log_interval}"
            )

    print("\nCOURBES DE FIABILITÉ — agrégat tous championnats")
    for market in MARKETS:
        print(f"\n### {market}")
        for version in VERSIONS:
            curve = report["reliability_curves_all_competitions"][market][version]
            print(f"  {version}: ECE={curve['ece']:.5f} | MCE={curve['mce']:.5f} | N={curve['n']}")
            for row in curve["bins"]:
                print(
                    f"    [{row['lower']:.1f}, {row['upper']:.1f}[ "
                    f"N={row['n']:4d} | prédit={row['mean_predicted']:.3f} "
                    f"| observé={row['observed_rate']:.3f} "
                    f"| écart={row['absolute_gap']:.3f}"
                )

    print("\nECE PAR COMPÉTITION (plus bas = meilleur)")
    for market in MARKETS:
        print(f"  {market}")
        for competition, values in report["ece_by_competition"][market].items():
            print(
                f"    {competition:<18} "
                f"Brut={values['Brut']['ece']:.5f} "
                f"Actif={values['Actif']['ece']:.5f}"
            )

    print("\nDIAGNOSTIC DES MATCHS IGNORÉS")
    if not report["skipped_matches"]:
        print("Aucun match ignoré.")
    else:
        for item in report["skipped_reason_counts"]:
            print(
                f"  {item['competition']} | {item['error_type']} | "
                f"{item['reason']} : {item['count']}"
            )
        print("Détail match par match :")
        for item in report["skipped_matches"]:
            print(
                f"  ID={item['match_id']} | {item['match_date']} | "
                f"{item['competition']} | {item['home_team_name'] or item['home_team_id']} "
                f"vs {item['away_team_name'] or item['away_team_id']} | "
                f"{item['error_type']}: {item['reason']}"
            )


def export_reports(report, output_dir):
    output_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    json_path = output_dir / f"calibration_audit_{stamp}.json"
    reliability_path = output_dir / f"calibration_reliability_{stamp}.csv"
    skipped_path = output_dir / f"calibration_skipped_{stamp}.csv"

    json_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    with reliability_path.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(
            file,
            fieldnames=[
                "market", "version", "bin", "lower", "upper", "n",
                "mean_predicted", "observed_rate", "absolute_gap",
            ],
        )
        writer.writeheader()
        for market, versions in report["reliability_curves_all_competitions"].items():
            for version, curve in versions.items():
                for row in curve["bins"]:
                    writer.writerow({
                        "market": market, "version": version, **row,
                    })

    with skipped_path.open("w", newline="", encoding="utf-8-sig") as file:
        fields = [
            "match_id", "competition", "match_date", "home_team_id",
            "away_team_id", "home_team_name", "away_team_name",
            "error_type", "reason",
        ]
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        writer.writerows(report["skipped_matches"])

    return json_path, reliability_path, skipped_path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir", type=Path,
        default=ROOT_DIR / "reports" / "calibration_validation",
        help="Dossier local des exports JSON/CSV.",
    )
    args = parser.parse_args()

    print("Lecture seule PostgreSQL | aucun appel API | aucun modèle modifié")
    print("Chargement du registre actif...")
    registry, total, records, skipped = evaluate_matches()
    if not records:
        raise RuntimeError(
            "Aucun match n'a pu être évalué. Vérifie la période, le schéma "
            "PostgreSQL et les causes d'exclusion avant de produire un rapport."
        )
    report = build_report(registry, total, records, skipped)
    print_report(report)
    paths = export_reports(report, args.output_dir)
    print("\nRapports locaux créés :")
    for path in paths:
        print(f"  {path}")
    print("\nFin de l'audit. La base et les registres de modèles sont inchangés.")


if __name__ == "__main__":
    main()
