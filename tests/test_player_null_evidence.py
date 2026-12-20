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


class NullSampleSelectionTests(unittest.TestCase):
    def test_minute_bucket_classification(self):
        from scripts.audit_player_null_evidence import minute_bucket_for

        self.assertEqual(minute_bucket_for(None), "minutes_unknown")
        self.assertEqual(minute_bucket_for(0), "no_minutes")
        self.assertEqual(minute_bucket_for(17), "played_minutes_gt_0")

    def test_samples_are_limited_per_field_and_balanced_by_minutes(self):
        from scripts.audit_player_null_evidence import select_balanced_samples

        candidates = {
            "goals": {
                "minutes_unknown": [{"field": "goals", "minute_bucket": "minutes_unknown", "id": 1}],
                "played_minutes_gt_0": [
                    {"field": "goals", "minute_bucket": "played_minutes_gt_0", "id": 2},
                    {"field": "goals", "minute_bucket": "played_minutes_gt_0", "id": 3},
                ],
                "no_minutes": [{"field": "goals", "minute_bucket": "no_minutes", "id": 4}],
            },
            "assists": {
                "played_minutes_gt_0": [{"field": "assists", "minute_bucket": "played_minutes_gt_0", "id": 5}],
            },
        }

        selected = select_balanced_samples(candidates, limit=3)
        goals = [sample for sample in selected if sample["field"] == "goals"]
        assists = [sample for sample in selected if sample["field"] == "assists"]

        self.assertEqual(len(goals), 3)
        self.assertEqual(
            {sample["minute_bucket"] for sample in goals},
            {"minutes_unknown", "no_minutes", "played_minutes_gt_0"},
        )
        self.assertEqual(len(assists), 1)
        self.assertLessEqual(len(goals), 3)


if __name__ == "__main__":
    unittest.main()
