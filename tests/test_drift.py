import json
import unittest
from datetime import date
from itertools import islice

from evaluation import drift as d
from firefly import journal, learning
from firefly.adaptation import select_window


class DriftTest(unittest.TestCase):
    def test_mode_change_recomputes_preview_without_changing_preference(self):
        today = date(2026, 1, 1)
        s = journal.initial()
        s["evidence"] = [dict(id=i, scene="stress", session=i, style=v, suppress=True)
                         for i, v in enumerate(["ask"] * 5 + ["listen"] * 3)]
        for mode, eligible, total in (("stable", False, 8), ("adaptive", True, 3),
                                      ("short", True, 3), ("stable", False, 8)):
            journal.apply(s, dict(kind="memory_mode", mode=mode), today)
            view = journal.public(s, today)
            candidate = view["candidates"][0]
            self.assertEqual((candidate["eligible"], candidate["total"]), (eligible, total))
            self.assertEqual(view["memory_mode"], mode)
            self.assertEqual(view["policy"]["stress"], "ask")
            self.assertEqual(len(s["evidence"]), 8)
        with self.assertRaises(ValueError):
            journal.apply(s, dict(kind="memory_mode", mode="automatic"), today)

    def test_vote_suffix_and_input_immutability(self):
        cases = [
            ([], []),
            (["listen"] * 9, ["listen"] * 8),
            (["ask"] * 5 + ["step"] * 3, ["step"] * 3),
            (["ask"] * 6 + ["step"] * 2, ["ask"] * 6 + ["step"] * 2),
            (["listen", "ask"] * 4, ["listen", "ask"] * 4),
            (["ask"] * 5 + ["step", "step", "listen"], ["ask"] * 5 + ["step", "step", "listen"]),
        ]
        for votes, expected in cases:
            before = votes.copy()
            picked = select_window(votes)
            self.assertEqual(votes, before)
            self.assertIsNot(picked, votes)
            self.assertEqual(picked, expected)
        with self.assertRaises(ValueError):
            select_window(["unknown"])

    def test_effective_window_never_claims_synthetic_votes(self):
        state = journal.initial()
        state["adaptive"] = True
        votes = ["ask"] * 5 + ["step"] * 3
        state["evidence"] = [dict(scene="stress", id=i, session=i, style=v, suppress=True)
                             for i, v in enumerate(votes, 1)]
        proposal = learning.candidates(state)[0]
        self.assertEqual(proposal["evidence_ids"], [6, 7, 8])
        self.assertEqual(proposal["guards"], 48)
        self.assertTrue(proposal["eligible"])
        self.assertEqual(len(state["evidence"]), 8)
        self.assertEqual(state["policy"]["stress"], "ask")
        state["adaptive"] = False
        self.assertFalse(learning.candidates(state)[0]["eligible"])

    def test_same_trajectory_as_actual_feedback_path(self):
        turns = ["ask"] * 10 + ["listen"] * 3 + [None, "step", "step", "ask"] + ["ask"] * 9
        today = date(2026, 12, 1)
        for method in ("fixed_8", "adaptive"):
            state = journal.initial()
            state["adaptive"] = method == "adaptive"
            for (pred, edits), vote in zip(d.predict("stress", turns), turns):
                self.assertEqual(state["policy"]["stress"], pred[method])
                journal.apply(state, {"kind": "new_session"}, today)
                state["revision"] += 1
                journal.note(state, "", "assistant", trace=dict(scene="stress", style=pred[method],
                                                               learnable=True, suppress=True))
                if vote is not None:
                    journal.apply(state, dict(kind="feedback", style=vote, id=state["messages"][-1]["id"]), today)
                    if any(c["eligible"] for c in learning.candidates(state)):
                        journal.apply(state, {"kind": "adopt", "scene": "stress"}, today)
                self.assertEqual(state["policy"]["stress"], edits.get(method, pred[method]))

    def test_prefix_is_invariant_to_future_votes(self):
        past = ["ask"] * 8 + ["listen"] * 2
        lhs = list(d.predict("stress", past + ["listen", "ask", None]))
        rhs = list(d.predict("stress", past + ["ask", "step", "listen"]))
        self.assertEqual(lhs[:len(past)], rhs[:len(past)])
        self.assertEqual(lhs[len(past)][0], rhs[len(past)][0])
        self.assertEqual(lhs[len(past)][1]["adaptive"], "listen")
        self.assertNotIn("adaptive", rhs[len(past)][1])

    def test_paired_counterexample_and_equal_noise(self):
        for block in islice(d.generate(d.SPLITS["dev"]), 12):
            pivot = block["change"]["change_at"]
            self.assertEqual(block["change"]["votes"][:pivot + 3], block["burst_3"]["votes"][:pivot + 3])
            self.assertNotEqual(block["change"]["truth"][pivot], block["burst_3"]["truth"][pivot])
            for name in ("scattered_3", "burst_3", "early_3"):
                wrong = [i for i, x in enumerate(block[name]["votes"]) if x != block[name]["truth"][i]]
                self.assertEqual(len(wrong), 3)
                if name != "early_3":
                    self.assertEqual(sum(wrong), (pivot + 1) * 3)

    def test_recovery_counts_censoring(self):
        self.assertEqual(d.recovery([True] * d.HORIZON), 0)
        self.assertEqual(d.recovery([True, False] * (d.HORIZON // 2)), d.HORIZON)
        self.assertEqual(d.recovery([False] * (d.HORIZON - 2) + [True, True]), d.HORIZON - 2)
        with self.assertRaises(ValueError):
            d.recovery([True, True])

    def test_frozen_reports(self):
        report = d.report()
        self.assertEqual(json.loads(json.dumps(report)), json.loads(d.REPORT.read_text(encoding="utf-8")))
        for key, expected in (("dev", "f6bd8bb5a41adb8fc8f3fbe81137bad433a0f473ddc5a6a51e01de7c9ef1cc98"),
                              ("test", "de6b602b91ca18a0ed593681537272323d81678aab653a6a8c0f4f5729938b27")):
            result = report["splits"][key]
            self.assertEqual(expected, result["stream_sha256"])
            for group in result["conditions"].values():
                totals = group["totals"]
                for method, paired in group["adaptive_minus"].items():
                    self.assertEqual(paired["fixed_decisions"] - paired["broken_decisions"], paired["net_hits"])
                    self.assertEqual(group["metrics"]["adaptive"]["hits"] - group["metrics"][method]["hits"],
                                     paired["net_hits"])
                for m in group["metrics"].values():
                    self.assertLessEqual(m["correct_to_wrong"], m["wrong_updates"])
                    self.assertLessEqual(m["wrong_updates"], m["updates"])
                    if totals["changes"]:
                        self.assertEqual(totals["post_decisions"], d.HORIZON * totals["changes"])
                        self.assertLessEqual(m["post_hits"], totals["post_decisions"])
                        self.assertGreaterEqual(m["wait_sum"], m["unrecovered"] * d.HORIZON)
