"""Tests for the scoring harness. No network, no model calls."""
import json
import unittest
from unittest.mock import patch

from evaluation import run_companion as ev


def example(uid="x", text="一块小饼干"):
    return dict(id=uid, group="fixture", text=text, scene="chat",
                override=None, suppress=False)


class TestCompanionEval(unittest.TestCase):
    def test_no_text_or_id_overlap(self):
        seed = {"stress": ["好累"], "plan": ["做个计划"], "chat": ["晴天"]}
        for cases in ([example(text="好，累！")],
                      [example(), example("y", "一块 小饼干。")],
                      [example(), example(text="另一块")]):
            with self.assertRaises(ValueError):
                ev.validate(cases, seed)
        seed["plan"].append("晴天！")
        with self.assertRaises(ValueError):
            ev.validate([example()], seed)

    def test_parser_receives_text_only(self):
        c = example()
        route = dict(scene="chat", override=None, suppress=False)
        with patch.object(ev.routing, "parse", return_value=route) as parse:
            parsed = ev.parse_cases([c], "knn")
            parse.assert_called_once_with(c["text"], baseline="knn")
        self.assertEqual(parsed[0]["errors"], [])
        self.assertIsNone(ev.routing_metrics(parsed)["missed_suppression_fn"]["rate"])

    def test_explicit_intent_beats_all_profiles_and_gates_are_invariant(self):
        rows = [
            dict(example(), scene="plan", override="ask", suppress=True,
                 route=dict(scene="stress", override="ask", suppress=True)),
            dict(example("y"), scene="plan",
                 route=dict(scene="plan", override=None, suppress=False)),
        ]
        scores, transitions, _ = ev.compare(rows, ev.PROFILE)
        for strategy in scores.values():
            self.assertEqual(strategy["explicit"], ev.metric(1, 1))
        self.assertEqual(scores["global_last"]["missed_step"], ev.metric(1, 1))
        self.assertEqual(transitions["global_last"]["fixed_by_scoped"], ["y"])
        with patch.object(ev.routing, "decide", return_value=("ask", True)):
            with self.assertRaises(AssertionError):
                ev.compare(rows, ev.PROFILE)

    def test_scope_can_hurt_when_scene_is_wrong(self):
        rows = [dict(example(), route=dict(scene="plan", override=None, suppress=False))]
        scores, transitions, _ = ev.compare(rows, ev.PROFILE)
        self.assertEqual(scores["scoped"]["unsolicited_step"], ev.metric(1, 1))
        self.assertEqual(transitions["global_last"]["broken_by_scoped"], ["x"])

    def test_frozen_data_and_denominators(self):
        with patch.object(ev, "fingerprint", return_value="different"):
            with self.assertRaisesRegex(ValueError, "holdout"):
                ev.run()
        with patch.object(ev, "fingerprint", side_effect=[ev.HOLDOUT_SHA, "different"]):
            with self.assertRaisesRegex(ValueError, "seed"):
                ev.run()
        result = ev.run()
        self.assertEqual(result["data"]["normalized_overlap"], 0)
        self.assertEqual(result["always_silent"]["fp"], ev.metric(24, 24))
        self.assertEqual(result["never_silent"]["fn"], ev.metric(60, 60))
        for mode in ev.MODES:
            item = result["modes"][mode]
            self.assertEqual(len(item["decisions"]), 84)
            self.assertEqual(item["routing"]["missed_suppression_fn"]["n"], 60)
            self.assertEqual(item["routing"]["unneeded_suppression_fp"]["n"], 24)
            for metrics in item["policies"].values():
                self.assertEqual(metrics["explicit"]["n"], 63)
                self.assertEqual(metrics["implicit"]["n"], 21)
                self.assertEqual(metrics["unsolicited_step"]["n"], 56)
                self.assertEqual(metrics["missed_step"]["n"], 28)
        self.assertEqual(result, json.loads(ev.REPORT.read_text(encoding="utf-8")),
                         "The checked-in report does not match this implementation.")


if __name__ == "__main__":
    unittest.main()
