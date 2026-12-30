import os
import unittest
from datetime import date
from unittest.mock import patch

from firefly import journal, studio, voice


@patch.dict(os.environ, FIREFLY_BASE_URL="")
class NamedRecallTests(unittest.TestCase):
    def setUp(self):
        self.state = journal.initial()

    def send(self, kind, **fields):
        journal.apply(self.state, dict(kind=kind, **fields), date(2026, 8, 1))

    def say(self, text):
        self.send("chat", text=text)
        return self.state["messages"][-1]["content"]

    def test_request_survives_session_but_never_enters_model_history(self):
        self.say("记住：收音暗号是青瓦七号")
        self.send("new_session")
        question = "上次托你记的收音暗号是什么来着？"
        with patch.object(voice, "respond", wraps=voice.respond) as respond:
            self.assertIn("青瓦七号", self.say(question))
            respond.assert_not_called()
            pair = self.state["messages"]
            self.assertEqual([m["role"] for m in pair], ["user", "assistant"])
            self.assertTrue(all(m.get("local_memo") and "trace" not in m for m in pair))
            self.say("我想聊聊最近读的书")
            self.assertEqual(respond.call_args.kwargs["history"], [])
        self.say("忘记这条记忆")
        self.assertNotIn("青瓦七号", str(self.state))
        self.assertNotIn(question, str(self.state))
        self.assertNotIn("青瓦七号", self.say(question))
        self.assertTrue(self.state["messages"][-1].get("local_memo"))

    def test_named_reads_only_match_the_active_characters_exact_key(self):
        self.say("记住：柜门编号是北七")
        self.send("persona_preview", name="小鹿")
        self.send("persona_adopt")
        question = "我之前请你记住的柜门编号是啥？"
        self.assertNotIn("北七", self.say(question))
        self.assertTrue(self.state["messages"][-1].get("local_memo"))
        self.say("记住：柜门编号：南三")
        self.assertIn("南三", self.say("小鹿，你还记得我让你记下的柜门编号吗？"))
        self.assertIn("南三", self.say("你还记得我让你记住的是什么吗？"))
        for key in ("编号", "柜门", "柜门编号牌", "南三", "座位号"):
            with self.subTest(key=key):
                reply = self.say(f"上次你帮我记的{key}是什么？")
                self.assertNotIn("南三", reply)
                self.assertNotIn("柜门编号", reply)
                self.assertTrue(all(m.get("local_memo") for m in self.state["messages"][-2:]))
        self.send("persona_switch", id="default")
        self.assertIn("北七", self.say("流萤，" + question))

    def test_read_does_not_include_an_unrelated_clause_or_stale_value(self):
        self.say("记住：门卡-A2 = 4817，备注是临时借用")
        question = "我之前让你记录的门卡-A2是多少？"
        reply = self.say(question)
        self.assertIn("4817", reply)
        self.assertNotIn("临时借用", reply)
        self.say("记住：备用卡号是0522")
        self.assertNotIn("4817", str(self.state))
        self.assertNotIn("0522", self.say(question))

    def test_unstructured_memo_is_available_only_through_generic_read(self):
        self.say("记住：周末别忘了带雨伞")
        self.assertNotIn("周末", self.say("上次托你记的雨伞是什么？"))
        self.assertTrue(self.state["messages"][-1].get("local_memo"))
        self.assertIn("周末别忘了带雨伞", self.say("我让你记住了什么？"))

    def test_quoted_reported_or_negated_questions_do_not_trigger_recall(self):
        self.say("记住：收音暗号是青瓦七号")
        for text in ("上次他托你记的收音暗号是什么？", "朋友问我上次托你记的收音暗号是什么？",
                     "“上次托你记的收音暗号是什么来着？”", "不要告诉我上次托你记的收音暗号是什么",
                     "我没让你记的收音暗号是什么？", "上次托你记的不是收音暗号吗？",
                     "上次托你记的收音暗号不是七号吗？", "上次托你记的收音暗号是什么？别回答。",
                     "收音暗号是什么？"):
            with self.subTest(text=text):
                before = list(self.state["messages"])
                self.assertFalse(studio.handle_memo(self.state, text))
                self.assertEqual(self.state["messages"], before)
