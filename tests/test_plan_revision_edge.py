"""Exercise local plan revision through the same draft/accept events as the UI."""
import os
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from firefly.store import Store


class PlanRevisionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "test.sqlite3"
        self.reopen()
        self.send("draft", title="复习材料力学")
        self.send("accept")
        self.original = self.send("step", evidence="梁弯曲例题已校对")["steps"]

    def reopen(self):
        self.store = Store(self.path, lambda: date(2027, 6, 2))

    def send(self, action, **fields):
        event = dict(kind="plan_" + action, revision=self.store.read("test")["revision"], **fields)
        return self.store.write("test", event)["mission"]

    def revise(self, instruction, mode="offline"):
        plan = self.send("revise", instruction=instruction, mode=mode)
        self.assertEqual(plan["draft"]["calls"], 0)
        return plan["draft"]

    def test_accept_after_reopen_preserves_evidence_pause_and_every_time_limit(self):
        self.send("pause")
        draft = self.revise("改为 2 步，每步用十二分钟")
        self.reopen()
        before = self.store.read("test")["mission"]
        self.assertEqual((before["version"], before["steps"]), (1, self.original))
        self.assertEqual(before["draft"], draft)
        with self.assertRaises(ValueError):
            self.send("resume")
        result = self.send("accept")
        self.assertEqual((result["status"], result["version"]), ("paused", 2))
        self.assertEqual(result["steps"][0], self.original[0])
        self.assertEqual(len(result["steps"]), 3)
        for step in result["steps"][1:]:
            self.assertFalse(step["evidence"])
            self.assertRegex(step["text"], r"(?:十二|12)\s*分钟")

    def test_add_two_actions_in_order_without_replacing_originals(self):
        draft = self.revise("增加一次调研和一次演练")
        self.assertEqual(len(draft["texts"]), 5)
        for step in self.original[1:]:
            self.assertIn(step["text"], draft["texts"])
        self.assertIn("调研", draft["texts"][-2])
        self.assertIn("演练", draft["texts"][-1])

    def test_negation_filters_even_an_existing_template_step(self):
        draft = self.revise("取消复盘，剩下只做两步排练，每次半小时")
        self.assertEqual(len(draft["texts"]), 2)
        for text in draft["texts"]:
            self.assertNotIn("复盘", text)
            self.assertRegex(text, "演练|排练")
            self.assertRegex(text, "半小时|30分钟")

    def test_final_correction_wins_and_one_step_can_contain_two_requests(self):
        draft = self.revise("原定四步，每次三十分钟，改为一步，先演练再复盘，每次改成 7 分钟")
        self.assertEqual(len(draft["texts"]), 1)
        self.assertRegex(draft["texts"][0], "演练.*复盘")
        self.assertRegex(draft["texts"][0], r"7\s*分钟")
        self.assertNotIn("三十", draft["texts"][0])

    def test_retime_only_the_unfinished_steps_after_expansion(self):
        self.revise("每次23分钟，保留两步")
        self.send("accept")
        original = self.send("step", evidence="列出三条公式")["steps"]
        self.revise("拆成三步，每一步改成11分钟")
        revised = self.send("accept")["steps"]
        self.assertEqual(original[:2], revised[:2])
        self.assertEqual(len(revised), 5)
        self.assertEqual(len(set(s["text"] for s in revised)), 5)
        for step in revised[2:]:
            self.assertNotIn("23", step["text"])
            self.assertEqual(step["text"].count("11分钟"), 1)

    def test_total_count_and_increment_are_distinct_and_reuse_confirmed_time(self):
        draft = self.revise("总共两步，每项14分钟")
        self.assertEqual(len(draft["texts"]), 2)
        self.assertTrue(all("14分钟" in s for s in draft["texts"]))
        self.send("accept")
        extended = self.revise("再加一步检查")
        self.assertEqual(extended["texts"][:2], draft["texts"])
        self.assertEqual(len(extended["texts"]), 3)
        self.assertRegex(extended["texts"][2], "14分钟.*检查")

    def test_declined_change_is_not_a_new_limit_or_an_order_to_delete_old_work(self):
        draft = self.revise("每次18分钟，不要改成25分钟，也不用增加一轮复盘")
        self.assertEqual(len(draft["texts"]), len(self.original) - 1)
        for text, step in zip(draft["texts"], self.original[1:]):
            self.assertIn("18分钟", text)
            self.assertNotIn("25分钟", text)
            self.assertIn(step["text"], text)

    def test_local_fallback_obeys_the_same_constraints(self):
        with patch.dict(os.environ, FIREFLY_BASE_URL=""):
            draft = self.revise("两步，先调研，后复盘，各用 1 小时", mode="review")
        self.assertEqual(draft["mode"], "fallback")
        self.assertTrue(draft["warnings"])
        self.assertIn("调研", draft["texts"][0])
        self.assertIn("复盘", draft["texts"][1])
        self.assertTrue(all("1小时" in s.replace(" ", "") for s in draft["texts"]))
        self.assertEqual(self.send("discard")["steps"], self.original)

    def test_unknown_or_ambiguous_requests_prompt_instead_of_fabricating_actions(self):
        for request in ("把字幕全部改成红色", "总共只有45分钟", "每次20分钟或40分钟",
                        "改成两步，第一步10分钟，第二步25分钟", "分成十步，每次半小时",
                        "每次10到30分钟", "改成两步或三步", "只有最后一步限20分钟",
                        "请自动提交作业并标记完成", "不要增加演练"):
            with self.subTest(request=request):
                draft = self.revise(request)
                self.assertEqual(self.send("discard")["steps"], self.original)
                self.assertTrue(draft["warnings"])
                self.assertEqual(draft["texts"], [s["text"] for s in self.original[1:]])
