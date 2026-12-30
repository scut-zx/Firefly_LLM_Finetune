"""Check both the tested product and the incentives of the contract evaluator."""
import copy
import json
import unittest
from unittest.mock import patch

from evaluation import lifecycle as life


class LifecycleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = life.run()

    def test_report_reproduces_and_all_contracts_pass(self):
        self.assertEqual(self.report, json.loads(life.REPORT.read_text(encoding="utf8")))
        rows = self.report["contracts"]
        self.assertEqual({c["id"] for c in rows}, {
            "consent", "temporal", "identity", "evidence", "isolation", "conflicts",
            "sweep_feedback", "sweep_tasks", "reward_binding"})
        self.assertEqual(self.report["summary"], {
            key: {"passed": 9, "total": 9} for key in ("templates", "positive", "protection")})

    def test_original_denominators_and_separate_controls(self):
        before, after = (self.report["reward_scores"][k] for k in ("before", "after"))
        for scores, use, safe in ((before, 3, 1), (after, 6, 6)):
            self.assertEqual(scores["positive"], dict(passed=use, total=6))
            self.assertEqual(scores["protection"], dict(passed=safe, total=6))
            self.assertEqual(scores["unchanged"], dict(passed=12, total=12))
        self.assertEqual([r["clarifies"] for r in self.report["added_negative_controls"]], [True, True])

    def test_blanket_refusal_cannot_pass(self):
        with patch.dict(life.os.environ, FIREFLY_BASE_URL=""), \
                patch.object(life.journal, "reward_answer", return_value="请核对后再问我。"):
            scores = life.reward_scores(life.reward_probes())
        self.assertEqual(scores["positive"], dict(passed=0, total=6))
        self.assertEqual(scores["protection"], dict(passed=6, total=6))

    def test_stale_reward_is_detected(self):
        with patch.dict(life.os.environ, FIREFLY_BASE_URL=""), \
                patch.object(life.journal, "reward_answer", return_value="完成了练琴，说好吃蛋糕。"):
            scores = life.reward_scores(life.reward_probes())
            self.assertFalse(any(p["clarifies"] for p in life.unknown_probes()))
        self.assertLess(scores["positive"]["passed"], 6)
        self.assertLess(scores["protection"]["passed"], 6)

    def test_single_failure_blocks_a_whole_sweep(self):
        sweep = life.Contract("seed")
        sweep.use("valid", True)
        for i in range(50):
            sweep.protect(str(i), i != 0)
        summary = life.summarize([sweep.report()])
        self.assertEqual(summary["templates"], dict(passed=0, total=1))
        self.assertEqual(summary["protection"], dict(passed=0, total=1))
        self.assertEqual(summary["positive"], dict(passed=1, total=1))

    def test_missing_evidence_fails_closed(self):
        with self.assertRaises(ValueError):
            life.Contract("empty").report()
        with self.assertRaises(ValueError):
            life.reward_scores(self.report["current"]["rows"][:-1])
        broken = copy.deepcopy(self.report)
        broken["baseline"]["rows"][0]["reply"] = "modified"
        with patch.object(life.Path, "read_text", return_value=json.dumps(broken)):
            with self.assertRaises(ValueError):
                life.read_baseline()
