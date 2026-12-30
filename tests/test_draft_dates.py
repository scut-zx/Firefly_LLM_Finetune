"""A correction may replace a draft date only, never text in the draft."""
import unittest

from firefly.draft_dates import correction, split_correction


class DraftDateTests(unittest.TestCase):
    def test_inline_corrections_keep_original_draft(self):
        for text, draft, day in (
            ("约好明天把回放交给剪辑师，哎，明天说错了，改成后天。",
             "约好明天把回放交给剪辑师", "后天"),
            ("约好今天写报告，完成后吃芋圆。不是今天，是明天！",
             "约好今天写报告，完成后吃芋圆", "明天"),
            ("流萤，我们约定明天刷题，不对，应该是后天，做完之后喝茶。",
             "流萤，我们约定明天刷题，做完之后喝茶。", "后天"),
            ("提醒我 2028-03-01 发邮件，日期改为 2028-03-02。",
             "提醒我 2028-03-01 发邮件", "2028-03-02"),
            ("帮我记下明天复习 Unit 3, 完成后听 Jazz, 我说错了,是今天。",
             "帮我记下明天复习 Unit 3, 完成后听 Jazz", "今天"),
            ("约定明天读完小说，啊，不对，不是明天，是后天。",
             "约定明天读完小说", "后天"),
            ("提醒我今天整理说明书，日期改到明天，结束后喝抹茶",
             "提醒我今天整理说明书，结束后喝抹茶", "明天"),
        ):
            with self.subTest(text=text):
                self.assertEqual(split_correction(text), (draft, day))
                self.assertIsNone(correction(text))

    def test_whole_followup(self):
        for text, day in (
            ("刚才日期说错了，是后天，其他不变。", "后天"),
            ("我刚才说错了，应该是今天。", "今天"),
            ("不是明天，而是后天。", "后天"),
            ("刚才那份草稿的日期改到 2028-02-29，标题和奖励不变。", "2028-02-29"),
            ("日期写错了，改为明天吧。", "明天"),
            ("改成后天", "后天"),
            ("把明天改到后天。", "后天"),
            ("不对，不是明天，是今天。", "今天"),
            ("更正一下，日期是明天！", "明天"),
            ("日期改成2028-02-30", "2028-02-30"),  # Calendar validation belongs to journal.
        ):
            with self.subTest(text=text):
                self.assertEqual(correction(text), day)
                self.assertEqual(split_correction(text), (text, None))

    def test_decline_ambiguous_reported_and_negated_changes(self):
        for text in (
            "后天", "是后天", "后天再说吧", "日期改为后天吗", "改成今天？",
            "把标题改成后天", "奖励改成明天", "改成明天，奖励再加块糖",
            "改成后天，确认", "不是明天", "改成明天或后天", "改成明天，改成后天",
            "日期错了，可能是后天", "刚才日期说错了，是下周六", "改成大后天",
            "你别改成今天", "我没有说日期说错了，改成明天", "不用改，改为明天",
            "如果说错了，改成后天", "朋友说，日期改成后天", "他说日期说错了，是后天",
            "“刚才说错了，改成后天。”", "昨天说错了，改成今天", "刚才日期没错，改成明天",
            "朋友让我，改成后天", "先别，改成后天", "别人的要求是，改成后天",
            "小张发来，日期改成今天", "先不改，日期改成后天", "可能，改到后天",
        ):
            with self.subTest(text=text):
                self.assertIsNone(correction(text))
                source = "约好明天看书，" + text
                self.assertEqual(split_correction(source), (source, None))

    def test_ignore_non_drafts_and_literal_titles(self):
        for text in (
            "朋友说约好明天交卷，日期改成后天", "约好明天把标题改成后天",
            "约好明天把文案里的日期改成后天", "约好明天编辑文件名，改成后天",
            "约好明天读《不是今天，是明天》", "约好今天背台词“说错了，改成明天”",
            "约好明天看书，今天说错了，改成后天", "约好明天看书，完成后把名字改成后天",
            "约好明天看书，改成今天，不对，改成后天", "约好明天，改成后天",
            "约好明天看书，改成今天，完成后散步，改成后天",
            "约好明天看书，不是 2028 - 03 - 01，改为后天",
        ):
            with self.subTest(text=text):
                self.assertEqual(split_correction(text), (text, None))
