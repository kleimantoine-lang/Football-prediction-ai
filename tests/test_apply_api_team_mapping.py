"""Tests for the guarded API-Football team mapping apply script."""
import unittest

from scripts.apply_api_team_mapping import build_exact_mapping_plan


def proposal(api_id, api_name, local_id, local_name, status="exact_name_candidate",
             exact=True, existing=None):
    return {
        "api_team_id": api_id,
        "api_name": api_name,
        "status": status,
        "candidates": [{
            "local_team_id": local_id,
            "local_name": local_name,
            "country": "England",
            "existing_api_team_id": existing,
            "normalized_exact": exact,
        }],
    }


class ExactMappingPlanTests(unittest.TestCase):
    def test_includes_only_unique_exact_candidates(self):
        report = {"team_mapping_proposals": [
            proposal(33, "Manchester United", 10, "Manchester United FC"),
            proposal(39, "Wolves", 11, "Wolverhampton Wanderers", "strong_candidate_requires_review", False),
            proposal(530, "Atletico Madrid", 12, "Atletico Madrid", "ambiguous_exact_name"),
        ]}
        plan = build_exact_mapping_plan(report)
        self.assertEqual(len(plan), 1)
        self.assertEqual(plan[0]["api_team_id"], 33)
        self.assertEqual(plan[0]["local_team_id"], 10)

    def test_rejects_duplicate_api_ids(self):
        report = {"team_mapping_proposals": [
            proposal(33, "Manchester United", 10, "Manchester United FC"),
            proposal(33, "Manchester United", 11, "Manchester United"),
        ]}
        with self.assertRaisesRegex(ValueError, "API team ID dupliqué"):
            build_exact_mapping_plan(report)

    def test_rejects_duplicate_local_ids(self):
        report = {"team_mapping_proposals": [
            proposal(33, "Manchester United", 10, "Manchester United FC"),
            proposal(40, "Liverpool", 10, "Liverpool FC"),
        ]}
        with self.assertRaisesRegex(ValueError, "ID équipe local dupliqué"):
            build_exact_mapping_plan(report)

    def test_rejects_existing_conflicting_api_id(self):
        report = {"team_mapping_proposals": [
            proposal(33, "Manchester United", 10, "Manchester United FC", existing=99),
        ]}
        with self.assertRaisesRegex(ValueError, "Conflit préexistant"):
            build_exact_mapping_plan(report)

    def test_rejects_exact_status_without_single_exact_candidate(self):
        item = proposal(33, "Manchester United", 10, "Manchester United FC")
        item["candidates"][0]["normalized_exact"] = False
        with self.assertRaisesRegex(ValueError, "Proposition exacte invalide"):
            build_exact_mapping_plan({"team_mapping_proposals": [item]})

    def test_rejects_empty_plan(self):
        with self.assertRaisesRegex(ValueError, "Aucune correspondance exacte"):
            build_exact_mapping_plan({"team_mapping_proposals": [
                proposal(39, "Wolves", 11, "Wolverhampton", "strong_candidate_requires_review", False),
            ]})


if __name__ == "__main__":
    unittest.main()
