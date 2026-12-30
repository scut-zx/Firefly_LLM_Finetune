"""Metamorphic checks for attribution and scope. No evaluation cases imported."""
import unittest

from firefly.intent import own_text, parse
from firefly.routing import decide, DEFAULT


class IntentTest(unittest.TestCase):
    def check(self, text, scene, override=None, *, blocked=False):
        route = parse(text)
        expected = (scene, override, blocked, blocked or scene == "stress" or override == "listen")
        actual = tuple(route[k] for k in ("scene", "override", "blocked", "suppress"))
        self.assertEqual(expected, actual, text)

    def test_time_and_negation(self):
        for preface in ("我不焦虑", "昨晚很焦虑", "我压力不大", "今天没那么焦虑"):
            self.check(preface + "，想改简历。", "plan")
        for preface in ("今天很焦虑", "我不是不焦虑", "我现在压力很大"):
            self.check(preface + "，想改简历。", "stress")

    def test_speaker_ownership(self):
        self.check("室友很累。", "chat")
        self.check("室友很累，我也心累。", "stress")
        self.check("我想改简历，『直接告诉我下一步』是台词。", "plan")
        self.assertNotIn("今天", own_text("室友说『今天别催』，我想学素描。"))

    def test_quoted_text_does_not_mute(self):
        for left, right in ("“”", "「」", "『』", '""', "‘’"):
            q = f"同桌说{left}别催我，先听我讲{right}，今天想学素描。"
            self.check(q, "plan")
            self.check(q + "别问我的进度。", "plan", blocked=True)
        self.check("她说：别催我！我想学素描。", "plan")

    def test_permission_and_veto_have_different_effects(self):
        self.check("我很失落，你先问我需不需要建议，再给我下一步。", "stress", "ask")
        self.check("我很失落，不用先问，直接告诉我第一步。", "stress", "step")
        self.check("我先问你今天过得怎么样。", "chat")

    def test_general_request_vs_explicit_instruction(self):
        self.check("我想复习，给点建议吧。", "plan")
        self.check("我想复习，给一条建议吧。", "plan", "step")
        self.check("我想复习，别给意见，听我讲就好。", "plan", "listen")

    def test_follow_permission_independent_of_requested_step(self):
        self.check("我想复习，别提之前的约定，直接给我一步吧。", "plan", "step", blocked=True)
        route = parse("我想复习，别提之前的约定，还是可以提醒我。")
        self.assertFalse(route["blocked"])
        self.assertFalse(decide(route, DEFAULT, quiet=True)[1])

    def test_retracted_preference_preserves_earlier_emotion(self):
        self.check("我有点紧张，先听我说。算了，直接给我第一步。", "stress", "step")

    def test_short_unsupported_inputs(self):
        for text in ("", "？！", "🐾"):
            self.check(text, "chat")
