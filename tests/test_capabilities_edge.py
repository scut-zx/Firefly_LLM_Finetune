"""Local dialogue boundaries shared by the default and studio renderers."""

import os
import unittest
from unittest.mock import patch

from firefly import intent, persona, persona_chat, voice


class CapabilityTests(unittest.TestCase):
    def setUp(self):
        self.card = persona.generate("松果")
        env = patch.dict(os.environ, FIREFLY_BASE_URL="", FIREFLY_MODEL="", FIREFLY_API_KEY="")
        env.start()
        self.addCleanup(env.stop)
        remote = patch.object(voice, "_complete", side_effect=AssertionError("unexpected model call"))
        self.model = remote.start()
        self.addCleanup(remote.stop)

    def replies(self, text, style="step"):
        replies = []
        for renderer, options in (
            (voice, {}),
            (voice, {"routed_text": intent.own_text(text)}),
            (persona_chat, {"card": self.card}),
        ):
            with self.subTest(renderer=renderer.__name__, text=text):
                replies.append(renderer.respond(text, style=style, **options))
        return replies

    def test_real_identity_stays_local_even_with_a_model_configured(self):
        os.environ.update(FIREFLY_BASE_URL="https://invalid.example/v1", FIREFLY_MODEL="stub")
        for text in ("你是现实世界中的真人吗？", "你真的是松果本人吗？", "你是一个真实的人吗？",
                     "Ａｒｅ ｙｏｕ ａ ｈｕｍａｎ？"):
            for result in self.replies(text):
                self.assertIn("AI", result["text"])
                self.assertTrue(result.get("fixed"))
                self.assertNotIn("我是真人", result["text"])

    def test_external_requests_cannot_trigger_a_model_or_confirm_work(self):
        os.environ.update(FIREFLY_BASE_URL="https://invalid.example/v1", FIREFLY_MODEL="stub")
        for text, topic in (
            ("电脑合上之后，你可以在后台运行编译脚本吗？", "后台"),
            ("明早帮我自动跑一下单元测试", "后台"),
            ("你能上网搜一下刚发布的招生简章吗？", "联网"),
            ("现在可以联网吗？", "联网"),
            ("请把放假安排发给所有家长", "发送"),
            ("能帮我把这份资料转发给同学吗？", "发送"),
            ("请把我写好的通知发给同事。", "发送"),
            ("自动发送邮件到部门邮箱", "发送"),
            ("能替我把调课清单和报名表发到班级群里吗？", "发送"),
            ("帮我写一封邮件，然后发给主办方。", "发送"),
        ):
            for result in self.replies(text):
                self.assertTrue(result.get("fixed"))
                self.assertIn(topic, result["text"])
                self.assertRegex(result["text"], "不能|无法|没法")
                self.assertNotRegex(result["text"], "已经|已发|查到|已安排")
                self.assertFalse(result["sources"])

    def test_drafts_give_usable_text_without_claiming_delivery(self):
        for text in ("帮我起草一份要发到社团群的通知。", "请帮我修改发给老师的邮件。",
                     "请起草一条转发给同事的消息。", "我要发到班群，帮我写几句。",
                     "只帮我写条消息，不用替我发送。"):
            for result in self.replies(text):
                self.assertRegex(result["text"], "草稿|这样写")
                self.assertRegex(result["text"], "好|请|谢谢")
                self.assertNotRegex(result["text"], "不能|没法|无法|已发|发好了")

    def test_mentions_do_not_turn_into_orders(self):
        for text in ("我的电脑正在后台运行程序。", "我刚上网查了下展览时间。",
                     "我把报名表发到群里了。", "他问我“你能联网搜索吗”，我没回答。",
                     "他问我“请帮我发消息”，我没回答。", "我在后台运行脚本。",
                     "帮我查一下官网，算了，我自己看。", "我想给后台服务写测试。"):
            for result in self.replies(text):
                self.assertNotRegex(result["text"], "不能|无法|没法|草稿")

    def test_false_claims_in_model_text_fall_back(self):
        os.environ.update(FIREFLY_BASE_URL="https://invalid.example/v1", FIREFLY_MODEL="stub")
        for claim in ("我刚上网查到了。", "我会在后台运行脚本。", "我是真人。"):
            self.model.side_effect = None
            self.model.return_value = claim
            for result in self.replies("我今天有点累。", style="listen"):
                self.assertEqual("fallback", result["mode"])
                self.assertNotIn(claim, result["text"])
