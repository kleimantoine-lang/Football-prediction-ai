import unittest

from scripts.audit_player_null_evidence import classify_status


class NullEvidenceClassificationTests(unittest.TestCase):
    def test_explicit_zero_requires_matching_db_and_raw_values(self):
        self.assertEqual(classify_status({"goals": 0}, {"goals": "zero"}, "goals", 0), "zero_consistent")
        self.assertEqual(classify_status({"goals": 1}, {"goals": "zero"}, "goals", 1), "metadata_conflict_zero")
        self.assertEqual(classify_status({"goals": None}, {"goals": "zero"}, "goals", None), "metadata_conflict_zero")

    def test_null_is_not_zero(self):
        self.assertEqual(classify_status({"goals": None}, {"goals": "null"}, "goals", None), "null_unresolved")

    def test_missing_is_not_zero(self):
        self.assertEqual(classify_status({"goals": "MISSING"}, {"goals": "missing"}, "goals", None), "missing_unresolved")

    def test_unknown_status_is_reported(self):
        self.assertEqual(classify_status({}, {}, "goals", None), "null_without_status")
        self.assertEqual(classify_status({}, {}, "goals", 2), "value_without_status")

    def test_value_status_must_match_positive_value(self):
        self.assertEqual(classify_status({"goals": 2}, {"goals": "value"}, "goals", 2), "value_consistent")
        self.assertEqual(classify_status({"goals": 0}, {"goals": "value"}, "goals", 0), "metadata_conflict_value")


if __name__ == "__main__":
    unittest.main()
