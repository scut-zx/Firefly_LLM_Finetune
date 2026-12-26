import json
import unittest
from evaluation import return_replay as replay


class TestVisibleActions(unittest.TestCase):
    def test_transfer_split(self):
        from firefly.routing import normalize
        texts = {key: [normalize(row[s]["text"]) for row in replay.data(key) for s in ("a", "b")]
                 for key in replay.SUITES}
        self.assertEqual(48, len(set(texts["acceptance"])))
        self.assertFalse(set(texts["acceptance"]) & set(texts["initial"] + texts["transfer"]))

    def test_full_report(self):
        for suite in replay.SUITES:
            with self.subTest(suite=suite):
                report = replay.run(suite)
                self.assertEqual(report, json.loads(replay.files(suite)[3].read_text(encoding="utf8")))
                self.check_counts(report)

    def check_counts(self, report):
        for version in ("before", "after"):
            results = report[version]
            self.assertEqual(results["decisions"] + results["unwanted"] + results["missed"], 192)
            self.assertEqual(results["should_be_quiet"] + results["should_follow"], 192)
            self.assertEqual(sum(group["hit"] for group in results["groups"].values()), results["pairs"])
        self.assertEqual(report["after"]["pairs"] - report["before"]["pairs"],
                         len(report["fixed"]) - len(report["broken"]))

    def test_independent_observations(self):
        # If observation mutated the shared parent, the next same-day check would fail.
        self.assertEqual(replay.observe("今天别催我"), [False, False, True, True])
        self.assertEqual(replay.observe("我回来之前还在画画"), [True] * 4)
