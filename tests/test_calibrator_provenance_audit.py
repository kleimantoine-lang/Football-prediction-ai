import json
import tempfile
import unittest
from pathlib import Path

import joblib

from scripts.audit_calibrator_provenance import compare_registries, inspect_registry, sha256_file


class FakeCalibrator:
    def __init__(self, samples=250):
        self.is_fitted = True
        self.training_samples = samples
        self.min_samples = 100
        self.model = None


class CalibratorProvenanceAuditTests(unittest.TestCase):
    def test_sha256_is_stable(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "artifact.bin"
            path.write_bytes(b"football-model")
            self.assertEqual(sha256_file(path), sha256_file(path))
            self.assertEqual(len(sha256_file(path)), 64)

    def test_legacy_registry_is_reported_as_unknown(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            joblib.dump(
                {"method": "Platt Scaling", "calibrators": {
                    ("Liga", "over_2.5"): FakeCalibrator()
                }},
                directory / "registry.joblib",
            )
            result = inspect_registry(directory, "Test")
            self.assertEqual(result["provenance_status"], "UNKNOWN_LEGACY_ARTIFACT")
            self.assertTrue(result["warnings"])

    def test_manifest_hash_mismatch_is_detected(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            joblib.dump(
                {"method": "Platt Scaling", "calibrators": {
                    ("Liga", "over_2.5"): FakeCalibrator()
                }},
                directory / "registry.joblib",
            )
            (directory / "provenance.json").write_text(
                json.dumps({
                    "schema_version": 1,
                    "artifact": {"sha256": "0" * 64},
                    "calibrators": {"Liga|over_2.5": {"training_samples": 250}},
                    "training": {},
                    "source_sha256": {},
                }),
                encoding="utf-8",
            )
            result = inspect_registry(directory, "Test")
            self.assertEqual(result["provenance_status"], "INTEGRITY_MISMATCH")
            self.assertTrue(any("SHA-256" in error for error in result["errors"]))

    def test_registry_comparison_finds_different_sample_counts(self):
        active = {"artifact": {"sha256": "a"}, "calibrators": {
            "Liga|over_2.5": {"training_samples": 300, "min_samples": 100,
                              "coef": [[1.0]], "intercept": [0.0]}
        }}
        candidate = {"artifact": {"sha256": "b"}, "calibrators": {
            "Liga|over_2.5": {"training_samples": 250, "min_samples": 100,
                              "coef": [[1.2]], "intercept": [0.1]}
        }}
        result = compare_registries(active, candidate)
        self.assertFalse(result["same_artifact_sha256"])
        self.assertFalse(result["shared"]["Liga|over_2.5"]["same_training_samples"])
        self.assertFalse(result["shared"]["Liga|over_2.5"]["same_coefficients"])


if __name__ == "__main__":
    unittest.main()
