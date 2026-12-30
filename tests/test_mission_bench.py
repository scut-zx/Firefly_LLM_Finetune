"""Replay the local HTTP experiment once, including both sides of the review trade-off."""
import json
import unittest
from unittest.mock import patch

from evaluation import mission_bench as bench


class MissionBench(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # A caller with an enabled model must never forward its key to the fixture.
        with patch.dict(bench.os.environ, FIREFLY_API_KEY="test-only", FIREFLY_BASE_URL="https://invalid.invalid/v1"):
            cls.result = bench.run()
        cls.cases = {(row["case"], row["mode"]): row for row in cls.result["trials"]}

    def test_report_is_reproducible(self):
        self.assertEqual(self.result, json.loads(bench.REPORT.read_text(encoding="utf8")))
        self.assertEqual(len(self.cases), len(bench.CASES) * len(bench.MODES))
        for mode in bench.MODES:
            summary = self.result["summary"][mode]
            self.assertEqual(summary["draft_usable"], len(bench.CASES))
            self.assertEqual(summary["activated"], 0)
            self.assertEqual(summary["calls"]["planner"], 0 if mode == "offline" else 13)
            self.assertEqual(summary["calls"]["reviewer"], 7 if mode == "review" else 0)
            self.assertEqual(summary["calls"]["request_body_bytes"] > 0, mode != "offline")

    def test_before_review_gate(self):
        for name in bench.STRUCTURAL:
            for mode in ("single", "review"):
                with self.subTest(name=name, mode=mode):
                    row = self.cases[name, mode]
                    self.assertEqual(row["calls"]["reviewer"], 0)
                    self.assertEqual(row["path"], "fallback")
                    self.assertTrue(row["rejected_structure"])

    def test_semantic_faults_and_correlated_approval(self):
        for name in bench.SEMANTIC:
            self.assertTrue(self.cases[name, "single"]["exposed_gap"])
            reviewed = self.cases[name, "review"]
            self.assertEqual(reviewed["exposed_gap"], name == "reviewer_misses_gap")
            self.assertFalse(reviewed["contract"])  # Rejecting does not repair a plan.
            self.assertEqual(reviewed["calls"]["requests"], 2)

    def test_false_rejections_harm_availability(self):
        for name in bench.CLEAN:
            self.assertTrue(self.cases[name, "single"]["contract"])
            reviewed = self.cases[name, "review"]
            self.assertEqual(reviewed["contract"], name == "nominal")
            self.assertEqual(reviewed["path"], "review" if name == "nominal" else "fallback")

    def test_long_run(self):
        for mode, expected_calls in zip(bench.MODES, (0, 2, 4)):
            row = self.result["longitudinal"][mode]
            self.assertEqual(len(row["checks"]), 12)
            self.assertTrue(row["completed"] and all(row["checks"].values()))
            self.assertEqual(row["calls"]["requests"], expected_calls)
            self.assertEqual(row["revised_contract"], mode != "offline")
            self.assertEqual((row["sessions"], row["commits"]), (6, 20))
