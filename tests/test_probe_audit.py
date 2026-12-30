"""Integrity checks for the historical, paired follow-up and intent diagnostics."""
import json
import unittest

from evaluation import probe_audit as pa


class ProbeAuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = pa.run()

    def test_checked_in_audit(self):
        self.assertEqual(self.result, json.loads(pa.REPORT.read_text(encoding="utf8")))

    def test_rule_uses_only_current_clause(self):
        self.assertEqual(pa.time_rule("明天照常，今天别问。"), [False, False, True, True])
        self.assertEqual(pa.time_rule("今天照常，明天别催。"), [True, True, False, True])
        self.assertEqual(pa.time_rule("明天出门，别问。"), [False, True, True, True])
        self.assertEqual(pa.time_rule("今天别问，后天别问。"), [False, False, True, False])
        self.assertEqual(pa.time_rule("后天照常问。"), [True] * 4)

    def test_grain_and_controls(self):
        data = self.result["calendar"]
        self.assertEqual([data["delta"][key]["n"] for key in ("pair", "sentence", "probe")], [24, 48, 192])
        self.assertEqual(data["scores"]["always"]["correct"], 133)
        self.assertEqual(data["scores"]["never"]["correct"], 59)
        for name, score in data["scores"].items():
            self.assertEqual(score["correct"] + score["missed"] + score["unwanted"], 192)
            self.assertEqual(sum(x["n"] for x in score["aligned"].values()), 96)
            self.assertEqual(sum(x["n"] for x in score["by_scope"].values()), 192)
            if name in ("always", "never"):
                self.assertEqual(score["pairs"], 0)
                self.assertEqual(score["aligned"]["flip"]["correct"], 0)
        self.assertEqual(data["scores"]["pr1"]["by_scope"]["multi_day"]["unwanted"], 19)

    def test_timing_label_changes_even_when_pair_score_is_unchanged(self):
        data = self.result["calendar"]["delta"]
        self.assertEqual((len(data["probe"]["fixed"]), len(data["probe"]["broken"])), (35, 8))
        self.assertEqual(data["pair"]["broken"], [])
        self.assertIn("qa11.b.today_new", data["quiet"]["broken"])
        self.assertIn("qa11.b.day_after_new", data["quiet"]["fixed"])

    def test_no_incomplete_or_mistyped_predictions(self):
        items = [{"id": "x", "a": {"follow": [True] * 4}, "b": {"follow": [False] * 4}, "group": "test"}]
        for malformed in ({}, {"x": {"a": [1, 0, 0, 0]}}, {"x": {"a": [True] * 3}}):
            with self.assertRaises(ValueError):
                pa.calendar_score(items, malformed)
        with self.assertRaises(ValueError):
            pa.paired({"x": False}, {"y": False})

    def test_accounting(self):
        for section in ("calendar", "routing"):
            for change in self.result[section]["delta"].values():
                self.assertFalse(set(change["fixed"]) & set(change["broken"]))
                self.assertEqual(change["after"] - change["before"], change["net"])
        route = self.result["routing"]
        self.assertEqual(route["delta"]["pair"]["n"], 64)
        self.assertEqual(route["delta"]["quiet"]["net"], -3)
        errors = route["scores"]["clause"]["error_patterns"]
        self.assertEqual(sum(errors.values()), 38)
        self.assertEqual(sum(n for key, n in errors.items() if "scene" in key), 31)
        self.assertEqual(route["scores"]["clause"]["groups"]["reported"]["correct"], 0)
