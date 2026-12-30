import copy
import unittest
from datetime import date

from firefly import agenda


class AgendaTests(unittest.TestCase):
    today = date(2031, 12, 30)

    def setUp(self):
        self.tasks = [
            dict(due=due, title=title, reward="热可可")
            for due, title in [
                ("2031-12-30", "取书"),
                ("2031-12-31", "核对清单"),
                ("2031-12-31", "核对票据"),
                ("2032-01-01", "整理交接记录"),
                ("2032-01-02", "寄信"),
            ]
        ]

    def test_multiple_days_keep_dates_and_titles_together(self):
        before = copy.deepcopy(self.tasks)
        for question in (
            "明天和后天我在站里分别要做什么？",
            "明后两天分别有哪些安排？",
            "流萤，请帮我看看明天、后天的待办。",
            "我明天和后天各有什么任务？",
            "明天和后天，我在馆里各要完成哪些任务？",
            "请列出明天和后天我在办公室里的待办。",
            "2031-12-31 和 2032-01-01 的约定分别是什么？",
        ):
            with self.subTest(question=question):
                reply = agenda.answer(self.tasks, question, self.today)
                self.assertEqual(reply.splitlines(), [
                    "2031-12-31 · 核对清单",
                    "2031-12-31 · 核对票据",
                    "2032-01-01 · 整理交接记录",
                ])
        self.assertEqual(self.tasks, before)

    def test_non_consecutive_days_are_not_a_range(self):
        reply = agenda.answer(self.tasks, "今天和后天还有什么待办？", self.today)
        self.assertEqual(reply.splitlines(), ["2031-12-30 · 取书", "2032-01-01 · 整理交接记录"])

    def test_dates_are_selected_before_any_general_list_preview(self):
        earlier = [dict(title=f"其他任务{i}", due="2031-12-29") for i in range(10)]
        reply = agenda.answer(earlier + self.tasks, "明天都有什么待办？", self.today)
        self.assertEqual(reply.splitlines(), ["2031-12-31 · 核对清单", "2031-12-31 · 核对票据"])

    def test_due_and_pending_modifiers_restrict_the_same_day(self):
        for question in (
            "明天到期的待办还有哪些？", "只看明天到期的任务，有哪些？",
            "明天有哪些到期的约定？", "明天有到期的任务吗？", "明天到期、还要我做的有哪些？",
            "我只想看明天截止的待办，列一下吧。", "明天到期还没做的任务有哪几件？只报明天的。",
            "请只列出明天尚未完成的待办事项。", "帮我查一下，明天到期的待办是什么？",
            "明天有哪些待办？把那天要做的都列出来。", "明天我约好了做什么？",
            "2031-12-31 到期的任务里，哪些还没完成？", "明天还有哪些没做完的任务？",
        ):
            with self.subTest(question=question):
                self.assertEqual(agenda.answer(self.tasks, question, self.today),
                                 "2031-12-31 · 核对清单\n2031-12-31 · 核对票据")
                self.assertFalse(agenda.general_query_allowed(question))

    def test_due_interval_and_empty_scope(self):
        reply = agenda.answer(self.tasks, "从明天到后天到期的未完成任务有哪些？", self.today)
        self.assertEqual(reply.splitlines(), [f"{t['due']} · {t['title']}" for t in self.tasks[1:4]])
        self.assertIn("没有", agenda.answer(self.tasks, "2032-01-08有到期的待办吗？", self.today))

    def test_due_filter_cannot_erase_other_speakers_or_conflicting_instructions(self):
        for text in (
            "只看今天完成了的任务，有哪些？", "朋友说只看明天到期的任务，有哪些？",
            "我今天有到期的任务。", "今天到期的任务有什么奖励？", "今天到期的待办，取消吧。",
            "只看明天到期的任务，有哪些？只报后天的。", "明天有哪些待办？把那天要做的都删掉。",
        ):
            with self.subTest(text=text):
                self.assertIsNone(agenda.answer(self.tasks, text, self.today))
                self.assertFalse(agenda.general_query_allowed(text))

    def test_interval_includes_both_ends_and_intermediate_dates(self):
        for question in ("从今天到后天有什么约定？", "2031-12-30 至 2032-01-01 我需要做哪些事？"):
            with self.subTest(question=question):
                reply = agenda.answer(self.tasks, question, self.today)
                self.assertEqual(reply.splitlines(), [f"{t['due']} · {t['title']}" for t in self.tasks[:4]])

    def test_single_day_and_explicitly_empty_days(self):
        self.assertEqual(agenda.answer(self.tasks, "今天我还有什么要做的？", self.today),
                         "2031-12-30 · 取书")
        self.assertEqual(agenda.answer(self.tasks, "后天的安排是什么？", self.today),
                         "2032-01-01 · 整理交接记录")
        reply = agenda.answer(self.tasks, "2032-01-03 有哪些待办？", self.today)
        self.assertIn("2032-01-03", reply)
        self.assertIn("没有", reply)
        self.assertNotIn("寄信", reply)
        reply = agenda.answer([], "今天和后天分别要做什么？", self.today)
        self.assertIn("2031-12-30", reply)
        self.assertIn("2032-01-01", reply)
        self.assertNotIn("2031-12-31", reply)
        reply = agenda.answer(self.tasks[:1], "从今天到明天分别有什么任务？", self.today)
        self.assertIn("2031-12-30 · 取书", reply)
        self.assertIn("2031-12-31 · 没有", reply)

    def test_unclear_dates_do_not_fall_back_to_an_unfiltered_list(self):
        for question in ("明天还是后天有什么约定？", "后天到今天有什么任务？",
                         "2031-02-29 的待办有哪些？", "下周有什么安排？"):
            with self.subTest(question=question):
                reply = agenda.answer(self.tasks, question, self.today)
                self.assertIn("日期", reply)
                self.assertFalse(any(t["title"] in reply for t in self.tasks))
                self.assertFalse(agenda.general_query_allowed(question))

    def test_unrelated_text_never_authorizes_a_read(self):
        for text in (
            "“明天有哪些约定？”", "同事问我明天有哪些约定？", "如果明天有安排怎么办？",
            "明天记得提醒我看看后天有哪些约定", "取消明天的安排", "帮我安排明天的任务",
            "明天有哪些约定？算了，别说。", "明天别提任务了", "明天要做什么菜？",
            "明天你有什么安排？", "明天我该做什么好呢？", "明天我有安排。", "今天很累",
            "明天我在梦里要做什么？", "明天我在故事里要做什么？", "明天在奖励里有哪些任务？",
            "明天的任务完成后奖励是什么？", "待办都打勾了，说好吃什么？",
            "他说：“我们约定了什么？”", "不要告诉我有哪些待办", "她问还有什么任务",
        ):
            with self.subTest(text=text):
                self.assertIsNone(agenda.answer(self.tasks, text, self.today))
                self.assertFalse(agenda.general_query_allowed(text))

    def test_only_explicit_undated_reads_reach_the_general_list(self):
        for text in ("还有哪些待办？", "还有什么任务？", "我们约定了什么？",
                     "我很焦虑，但我想看一下还有什么约定？", "流萤，你还记得我们的约定吗？",
                     "查一下约定", "我们的约定是什么？"):
            with self.subTest(text=text):
                self.assertIsNone(agenda.answer(self.tasks, text, self.today))
                self.assertTrue(agenda.general_query_allowed(text))
        for text in ("今天还有哪些待办？", "下个月的约定有哪些？", "有没有周五的任务？"):
            with self.subTest(text=text):
                self.assertFalse(agenda.general_query_allowed(text))
