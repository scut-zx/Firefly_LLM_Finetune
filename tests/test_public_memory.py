"""No network or benchmark download is needed for the default test path."""
import copy
import json
import math
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from evaluation import public_memory as m


def sample():
    return dict(question="Which instrument do I play?", question_type="single-session-user",
                question_id="example", answer="gold text",
                haystack_session_ids=["answer_a", "noise", "answer_b"],
                answer_session_ids=["answer_a", "answer_b"],
                haystack_dates=["2024/01/02", "2024/01/01", "2024/01/03"],
                haystack_sessions=[
                    [dict(role="user", content="an instrument", has_answer=True)],
                    [dict(role="user", content="unrelated")],
                    [dict(role="assistant", content="instrument practice", has_answer=True),
                     dict(role="user", content="my lessons", has_answer=False)],
                ])


def trial(ids, previous, new):
    return dict(gold_ids=set(ids), sessions=6, type="test", metrics={
        method: {"all@5": new if method == "fusion" else previous}
        for method in m.METHODS})


class Retrieval(unittest.TestCase):
    def test_annotations_do_not_cross_text_boundary(self):
        before = sample()
        after = copy.deepcopy(before)
        after.update(answer="instrument", question_id="other_abs",
                     question_type="knowledge-update", answer_session_ids=["noise"],
                     haystack_session_ids=["unrelated", "answer_x", "noise"])
        for session in after["haystack_sessions"]:
            for turn in session:
                turn["has_answer"] = not turn.get("has_answer", False)
        for user_only in (False, True):
            original = m.project(before, user_only)
            self.assertEqual(original, m.project(after, user_only))
            self.assertNotIn("gold text", str(original))
            self.assertEqual(m.rank(*original), m.rank(*m.project(after, user_only)))

    def test_roles_are_not_interchangeable(self):
        row = sample()
        self.assertEqual(m.targets(row, True), {0})
        self.assertEqual(m.targets(row, False), {0, 2})
        self.assertEqual(m.project(row, True)[1][2], ["my lessons"])
        self.assertEqual(m.project(row, False)[1][2], ["instrument practice", "my lessons"])
        row["haystack_sessions"][0][0]["has_answer"] = False
        self.assertFalse(m.targets(row, True))
        self.assertTrue(m.targets(row, False))

    def test_missing_or_ambiguous_target_rejected(self):
        row = sample()
        row["answer_session_ids"].append("missing")
        with self.assertRaises(ValueError):
            m.targets(row, False)
        row = sample()
        row["haystack_session_ids"][1] = "answer_a"
        with self.assertRaises(ValueError):
            m.targets(row, False)

    def test_time_is_not_input_order_and_null_query_ties_are_consistent(self):
        result = m.rank("the?", [[], ["hello"], ["hello"]], ["2020", "2018", "2020"])
        for order in result.values():
            self.assertEqual(order, [0, 2, 1])
        ranked = m.rank("instrument", [["instrument"], [], ["hello"]], ["2019", "2020", "2021"])
        self.assertEqual(ranked["recent"], [2, 1, 0])
        self.assertEqual(ranked["session_bm25"], [0, 2, 1])

    def test_peak_turn_does_not_repeat_sessions(self):
        ranked = m.rank("specialist", [["specialist"] * 8, ["specialist"], []], ["1", "2", "3"])
        for order in ranked.values():
            self.assertEqual(sorted(order), [0, 1, 2])
        self.assertEqual(ranked["peak_turn"][0], 1)

    def test_all_any_fractional_and_official_discount(self):
        metrics = m.measure(list(range(8)), {1, 4, 7})
        self.assertEqual(metrics["all@5"], 0)
        self.assertEqual(metrics["any@5"], 1)
        self.assertEqual(metrics["all@10"], 1)
        self.assertAlmostEqual(metrics["coverage@5"], 2 / 3)
        self.assertAlmostEqual(metrics["lme_ndcg@5"],
                               (1 + 1 / math.log2(5)) / (2 + 1 / math.log2(3)))
        self.assertEqual(m.measure(list(range(6)), set(range(6)))["all@5"], 0)
        with self.assertRaises(ValueError):
            m.measure([0], set())

    def test_cluster_chaining_and_transition_counts(self):
        rows = [trial([1, 2], 0, 1), trial([3], 1, 0), trial([2, 3], 0, 0), trial([4], 1, 1)]
        self.assertEqual(sorted(map(len, m.clusters(rows))), [1, 3])
        self.assertEqual(m.summarize(rows)["fusion_vs_session@5"],
                         {"fixed": 1, "broken": 1, "both": 1, "neither": 1})
        self.assertIsNone(m.paired_interval(rows)["ci95"])
        self.assertIsNone(m.paired_interval([trial([i], 1, 1) for i in range(20)])["ci95"])
        self.assertEqual(m.paired_interval([trial([i], 0, 1) for i in range(20)])["ci95"], [1., 1.])

    def test_snapshot_guard_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "empty.json"
            path.write_text("[]", encoding="utf8")
            with patch.object(m.urllib.request, "urlopen") as download:
                with self.assertRaises(ValueError):
                    m.evaluate(path)
                download.assert_not_called()

    def test_report_denominators_and_paired_deltas(self):
        data = json.loads(m.REPORT.read_text(encoding="utf8"))
        self.assertEqual(data["source"]["sha256"], m.EXPECTED_SHA)
        self.assertEqual(data["audit"]["abstention_excluded"], 30)
        for key, count in (("full_dialogue", 470), ("user_only", 419)):
            entry = data[key]
            self.assertEqual(entry["overall"]["n"], count)
            self.assertEqual(entry["all5_feasible"], count - 3)
            for group in ("by_type", "by_supports"):
                self.assertEqual(sum(x["n"] for x in entry[group].values()), count)
                for method in m.METHODS:
                    n_hits = sum(x["methods"][method]["all@5_hits"] for x in entry[group].values())
                    self.assertEqual(n_hits, entry["overall"]["methods"][method]["all@5_hits"])
            for row in (entry["overall"], *entry["by_type"].values(), *entry["by_supports"].values()):
                base = row["methods"]["session_bm25"]["all@5_hits"]
                for candidate in ("peak_turn", "fusion"):
                    c = row[candidate + "_vs_session@5"]
                    self.assertEqual(sum(c.values()), row["n"])
                    self.assertEqual(c["fixed"] - c["broken"], row["methods"][candidate]["all@5_hits"] - base)
                for method in m.METHODS:
                    scores = row["methods"][method]
                    self.assertLessEqual(scores["all@5"], scores["coverage@5"])
                    self.assertLessEqual(scores["coverage@5"], scores["any@5"])
                    self.assertLessEqual(scores["all@5"], scores["all@10"])
