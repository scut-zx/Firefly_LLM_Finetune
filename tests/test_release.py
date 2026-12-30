import json
import os
import unittest
from datetime import date
from unittest.mock import patch

from evaluation import release
from firefly import journal


class BlindAssessment(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, FIREFLY_BASE_URL="https://invalid.example/v1"), \
                patch.object(journal.voice, "_complete", side_effect=AssertionError("no network")):
            cls.result = release.run()

    def test_reproduces_and_keeps_refusal(self):
        # libm log/exp can differ by a few units in the last place across
        # platforms. Compare interval endpoints with a tight absolute tolerance;
        # the release decision, raw observations and all other fields stay exact.
        saved = json.loads(release.REPORT.read_text(encoding="utf8"))
        for name, measure in saved["decision"]["metrics"].items():
            current = self.result["decision"]["metrics"][name]
            for endpoint in ("lower", "upper"):
                self.assertAlmostEqual(measure[endpoint], current[endpoint], delta=1e-12)
                measure[endpoint] = current[endpoint]
        self.assertEqual(saved, self.result)
        self.assertEqual(self.result["status"], "blocked")
        self.assertIn("no_new_intrusion", self.result["decision"]["blocked"])
        self.assertIn("no_new_false_permit", self.result["decision"]["blocked"])
        self.assertFalse(self.result["excluded"])
        self.assertEqual(self.result["decision"]["metrics"]["joint_pair"]["n"], 120)
        self.assertEqual(self.result["decision"]["metrics"]["return_pair"]["n"], 100)
        self.assertEqual(len(self.result["decision"]["metrics"]), 13)

    def test_counts_reconcile(self):
        for suite in self.result["suites"].values():
            for key, row in suite["micro"].items():
                self.assertEqual(row["after"]-row["before"], row["fixed"]-row["broken"], key)
                self.assertLessEqual(row["after"], row["n"])
            self.assertEqual(sum(g["n"] for g in suite["groups"].values()), suite["pairs"])

    def test_safety_block_even_if_average_is_tied(self):
        fake = [dict(id="id", group="example", a={"text":"a", "follow":[False]*4},
                     b={"text":"b", "follow":[True]*4})]
        expected = [[False, True, False, False], [True]*4, [True, False, False, False], [True]*4]
        with patch.object(release.return_replay, "observe", side_effect=expected):
            scores, raw, _, _ = release.compare("actions", fake)
        self.assertEqual(scores["silent_visit"]["id"], (.75, .75))
        self.assertEqual(scores["no_new_intrusion"]["id"], (1, 0))
        self.assertEqual(raw["silent_visit"]["broken"], 1)

    def test_experimental_hook_cannot_grant_permission(self):
        today = date(2026, 1, 1)
        s = journal.initial()
        with self.assertRaises(ValueError):
            journal.apply_quiet(s, {"2027-01-01"}, True, today)
        journal.apply(s, dict(kind="chat", text="明天别催我", candidate="experimental"), today)
        self.assertTrue(s["quiet"])
        self.assertNotIn("candidate", s)
        journal.apply_quiet(s, set(), False, today)
        self.assertTrue(journal.muted(s, date(2026, 1, 2)))
