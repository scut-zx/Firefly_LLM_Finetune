"""Single-turn offline routing. No field fixtures, state store or model needed."""
import unittest

from firefly import conversation, intent
from firefly.routing import decide


class ConversationEdgeTests(unittest.TestCase):
    def test_own_setback_and_recovery(self):
        for text in ("画到阴影的时候我又卡壳了。", "出门前我的精力已经耗光了。",
                     "我刚进屋，今天这点电快见底了。", "我的社交电量彻底用完了。"):
            with self.subTest(text=text):
                route = conversation.parse(text)
                self.assertEqual(route["scene"], "stress")
                self.assertTrue(route["suppress"])
                self.assertIsNone(route["override"])
        route = conversation.parse("我卡住了。现在已经缓过来了，我想继续写报告。")
        self.assertEqual(route["scene"], "plan")
        self.assertFalse(route["suppress"])

    def test_hesitations_do_not_consume_the_topic_or_leave_a_request_live(self):
        examples = (
            ("我很委屈，听我说吧……算了，撤回刚才那一句，给我一个建议。", "step"),
            ("我卡住了，给我一个建议。呃等一下，当我没说。", None),
            ("我卡住了，给个建议吧。慢着，收回上句话，听我絮叨两句就行。", "listen"),
        )
        for text, override in examples:
            with self.subTest(text=text):
                route = conversation.parse(text)
                self.assertEqual((route["scene"], route["override"]), ("stress", override))

    def test_explicit_listening_is_local_and_ordered(self):
        policy = dict(stress="step", plan="step", chat="ask")
        for text in ("我挺焦虑的。现在我只想发发牢骚。", "我就想吐一下槽。", "陪我一会儿就好。"):
            with self.subTest(text=text):
                self.assertEqual(decide(conversation.parse(text), policy), ("listen", False))
        for text, later in (("听我叨叨就行。先问我想不想听建议。", "ask"),
                            ("我只想吐个槽。现在直接告诉我第一步。", "step")):
            with self.subTest(text=text):
                self.assertEqual(conversation.parse(text)["override"], later)
        self.assertEqual(decide(conversation.parse("我很委屈。"), policy), ("step", False))

    def test_unrelated_mentions_pass_through(self):
        for text in ("我的电脑卡住了。", "刚把手机拿出来，我的电量快见底了。",
                     "同学说：“我卡住了，听我叨叨就好。”", "假如我卡住了怎么办？",
                     "你是不是觉得我卡住了？", "我昨天卡住了，今天没事了。",
                     "我没卡住。", "别只听我叨叨，直接说第一步。", "听我叨叨完再给建议。",
                     "给我一个建议，算了，先听我说。"):
            with self.subTest(text=text):
                self.assertEqual(conversation.parse(text), intent.parse(text))

    def test_permission_follows_the_original_text(self):
        for text in ("别催我。现在我卡住了，直接说第一步。", "明天别提醒我。我只想吐个槽。",
                     "我卡住了，直接给我一个建议。", "别追问了。听我叨叨两句。"):
            with self.subTest(text=text):
                expected = intent.parse(text)
                actual = conversation.parse(text)
                self.assertEqual(actual.keys(), expected.keys())
                self.assertEqual(actual["blocked"], expected["blocked"])
                self.assertTrue(actual["suppress"])
