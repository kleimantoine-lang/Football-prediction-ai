"""Read-only provenance and integrity audit for active/candidate calibrator registries."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import joblib

ROOT_DIR = Path(__file__).resolve().parents[1]
# Make project modules (notably src.* used by joblib pickles) importable
# when this script is launched directly from the scripts/ directory.
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
REGISTRY_DIRS = {
    "Actif": ROOT_DIR / "models" / "calibrators",
    "Candidat": ROOT_DIR / "models" / "calibrators_candidate",
}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def inspect_registry(directory: Path, label: str) -> dict:
    artifact = directory / "registry.joblib"
    manifest_path = directory / "provenance.json"
    result = {
        "label": label,
        "directory": str(directory),
        "artifact": {"path": str(artifact), "exists": artifact.is_file()},
        "manifest": {"path": str(manifest_path), "exists": manifest_path.is_file()},
        "calibrators": {},
        "errors": [],
        "warnings": [],
    }
    if not artifact.is_file():
        result["errors"].append("registry.joblib absent")
        return result

    stat = artifact.stat()
    result["artifact"].update({
        "size_bytes": stat.st_size,
        "modified_at_utc": datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(),
        "sha256": sha256_file(artifact),
    })
    try:
        payload = joblib.load(artifact)
    except Exception as error:  # noqa: BLE001
        result["errors"].append(
            f"Impossible de charger le registre : {type(error).__name__}: {error}"
        )
        return result

    if not isinstance(payload, dict) or not isinstance(payload.get("calibrators"), dict):
        result["errors"].append("Structure joblib inattendue : clé calibrators absente")
        return result

    result["artifact"]["method"] = payload.get("method")
    result["artifact"]["calibrator_count"] = len(payload["calibrators"])
    for key, calibrator in sorted(payload["calibrators"].items()):
        if not isinstance(key, tuple) or len(key) != 2:
            result["errors"].append(f"Clé de calibrateur invalide : {key!r}")
            continue
        competition, market = key
        model = getattr(calibrator, "model", None)
        coef = getattr(model, "coef_", None)
        intercept = getattr(model, "intercept_", None)
        classes = getattr(model, "classes_", None)
        result["calibrators"][f"{competition}|{market}"] = {
            "competition": str(competition),
            "market": str(market),
            "class": type(calibrator).__name__,
            "is_fitted": bool(getattr(calibrator, "is_fitted", False)),
            "training_samples": int(getattr(calibrator, "training_samples", 0)),
            "min_samples": int(getattr(calibrator, "min_samples", 0)),
            "estimator_class": type(model).__name__ if model is not None else None,
            "classes": classes.tolist() if classes is not None else None,
            "coef": coef.tolist() if coef is not None else None,
            "intercept": intercept.tolist() if intercept is not None else None,
        }

    if not manifest_path.is_file():
        result["warnings"].append(
            "Aucun provenance.json : la période et la source d'entraînement de cet "
            "artefact historique ne peuvent pas être prouvées."
        )
        result["provenance_status"] = "UNKNOWN_LEGACY_ARTIFACT"
        return result

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        result["errors"].append(f"Manifeste illisible : {error}")
        result["provenance_status"] = "INVALID_MANIFEST"
        return result

    result["manifest"]["schema_version"] = manifest.get("schema_version")
    result["manifest"]["created_at_utc"] = manifest.get("created_at_utc")
    result["manifest"]["training"] = manifest.get("training")
    result["manifest"]["source_sha256"] = manifest.get("source_sha256", {})

    if manifest.get("artifact", {}).get("sha256") != result["artifact"]["sha256"]:
        result["errors"].append("Le SHA-256 du registre ne correspond pas au manifeste.")

    declared = manifest.get("calibrators", {})
    actual = result["calibrators"]
    if set(declared) != set(actual):
        result["errors"].append(
            "Les clés de calibrateurs du manifeste ne correspondent pas au registre."
        )
    else:
        for key, values in actual.items():
            if declared[key].get("training_samples") != values["training_samples"]:
                result["errors"].append(f"Nombre d'échantillons incohérent pour {key}.")

    for relative_path, expected in manifest.get("source_sha256", {}).items():
        source_path = ROOT_DIR / relative_path
        if not source_path.is_file():
            result["warnings"].append(f"Fichier source de l'époque absent : {relative_path}")
        elif sha256_file(source_path) != expected:
            result["warnings"].append(
                f"Le code source actuel diffère de celui enregistré : {relative_path}"
            )

    result["provenance_status"] = (
        "VERIFIED_INTEGRITY" if not result["errors"] else "INTEGRITY_MISMATCH"
    )
    return result


def compare_registries(active: dict, candidate: dict) -> dict:
    active_models = active.get("calibrators", {})
    candidate_models = candidate.get("calibrators", {})
    active_keys = set(active_models)
    candidate_keys = set(candidate_models)
    comparisons = {}
    for key in sorted(active_keys & candidate_keys):
        left, right = active_models[key], candidate_models[key]
        comparisons[key] = {
            "same_training_samples": left["training_samples"] == right["training_samples"],
            "same_min_samples": left["min_samples"] == right["min_samples"],
            "same_coefficients": (
                left["coef"] == right["coef"] and left["intercept"] == right["intercept"]
            ),
        }
    active_hash = active.get("artifact", {}).get("sha256")
    candidate_hash = candidate.get("artifact", {}).get("sha256")
    return {
        "same_artifact_sha256": active_hash == candidate_hash and active_hash is not None,
        "active_only": sorted(active_keys - candidate_keys),
        "candidate_only": sorted(candidate_keys - active_keys),
        "shared_count": len(active_keys & candidate_keys),
        "shared": comparisons,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--active-dir", type=Path, default=REGISTRY_DIRS["Actif"])
    parser.add_argument("--candidate-dir", type=Path, default=REGISTRY_DIRS["Candidat"])
    parser.add_argument("--json-out", type=Path, help="Chemin facultatif d'export JSON.")
    args = parser.parse_args()

    print("AUDIT DE PROVENANCE DES CALIBRATEURS — LECTURE SEULE")
    print("Aucune connexion PostgreSQL, aucun appel API, aucun entraînement.")
    active = inspect_registry(args.active_dir, "Actif")
    candidate = inspect_registry(args.candidate_dir, "Candidat")
    comparison = compare_registries(active, candidate)
    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "read_only": True,
        "registries": {"Actif": active, "Candidat": candidate},
        "comparison": comparison,
    }

    for item in (active, candidate):
        print(f"\n{item['label']} : {item['artifact']['path']}")
        if item["artifact"]["exists"]:
            print(f"  SHA-256 : {item['artifact'].get('sha256')}")
            print(f"  Taille : {item['artifact'].get('size_bytes')} octets")
            print(f"  Calibrateurs : {item['artifact'].get('calibrator_count', 0)}")
            print(f"  Provenance : {item.get('provenance_status', 'NON VÉRIFIABLE')}")
        else:
            print("  ERREUR : registre absent")
        for warning in item["warnings"]:
            print(f"  AVERTISSEMENT : {warning}")
        for error in item["errors"]:
            print(f"  ERREUR : {error}")
        training = item.get("manifest", {}).get("training")
        if training:
            print(
                f"  Entraînement déclaré : {training.get('start_inclusive')} -> "
                f"{training.get('end_exclusive')} (fin exclue)"
            )
            print(f"  Commit déclaré : {training.get('git_commit')}")

    print("\nCOMPARAISON")
    print(f"  SHA-256 identiques : {comparison['same_artifact_sha256']}")
    print(f"  Calibrateurs communs : {comparison['shared_count']}")
    print(f"  Uniquement actif : {len(comparison['active_only'])}")
    print(f"  Uniquement candidat : {len(comparison['candidate_only'])}")

    if args.json_out:
        output = args.json_out.resolve()
        if output in (args.active_dir.resolve(), args.candidate_dir.resolve()):
            parser.error("--json-out doit être un fichier de rapport, pas un dossier modèle.")
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"\nRapport JSON : {output}")

    return 1 if active["errors"] or candidate["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
