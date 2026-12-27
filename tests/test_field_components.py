"""Regression checks on the actual public contract, separate from field ratings."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

from firefly import journal, voice
from firefly.store import Store, Conflict


class ResolutionTests(unittest.TestCase):
    def setUp(self):
        base = TemporaryDirectory()
        self.addCleanup(base.cleanup)
        self.path = Path(base.name) / "local.sqlite3"
        self.day = date(2028, 2, 28)
        self.db = Store(self.path, clock=lambda: self.day)
        self.state = self.db.read("test")

    def send(self, kind, **kwargs):
        self.state = self.db.write("test", dict(kind=kind, revision=self.state["revision"], **kwargs))
        return self.state

    def say(self, text):
        return self.send("chat", text=text)["messages"][-1]["content"]

    def test_local_memo_addressed_to_default_does_not_reach_model(self):
        with patch.dict("os.environ", FIREFLY_BASE_URL="https://invalid.example/v1"), \
                patch.object(voice, "_complete", side_effect=AssertionError("must be local")):
            self.say("流萤，记住：本周投递前校对标题")
            self.assertNotIn("校对标题", str(self.state["messages"]))
            self.assertIn("校对标题", self.say("我让你记住了什么？"))
            self.assertEqual(self.state["messages"][-2]["role"], "user")
            self.say("忘记这条记忆")
            self.assertNotIn("校对标题", str(self.db.snapshot("test")))

    def test_overlong_memo_still_rejected_no_partial_write(self):
        self.say("记住：原稿")
        snapshot = self.db.snapshot("test")
        with self.assertRaises(ValueError):
            self.say("记住：" + "稿"*201)
        self.assertEqual(snapshot, self.db.snapshot("test"))
        self.assertIn("原稿", self.say("读出备忘"))

    def test_user_name_is_not_canonical_id(self):
        self.send("persona_preview", name="Ｓｈｅｒｌｏｃｋ　Ｈｏｌｍｅｓ")
        card = self.send("persona_adopt")["studio"]["card"]
        self.assertEqual(card["name"], "Sherlock Holmes")
        self.assertEqual(card["canonical_name"], "福尔摩斯")

    def test_short_lived_silence_does_not_change_standing_permission(self):
        self.send("quiet", enabled=False)
        self.say("今天别催我")
        self.say("这次别再催我")
        self.assertEqual((self.state["quiet_default"], self.state["quiet_session"],
                          self.state["quiet"]), (False,True,True))
        self.send("quiet", enabled=True)
        self.send("quiet", enabled=False)
        self.assertTrue(self.state["quiet_session"])
        self.send("unmute_session")
        self.assertTrue(self.state["quiet"])
        self.send("unmute_date", day=str(self.day))
        self.assertFalse(self.state["quiet"])
        with self.assertRaises(ValueError):
            self.send("unmute_session")

    def test_day_capacity_and_no_partial_additions(self):
        from datetime import timedelta
        for n in range(3,33):
            self.send("mute_date", day=str(self.day+timedelta(days=n)))
        snapshot = self.db.snapshot("test")
        with self.assertRaises(ValueError):
            self.say("今明两天都别催我")
        self.assertEqual(snapshot, self.db.snapshot("test"))
        self.say("明天别催我")
        self.assertEqual(len(self.state["quiet_dates"]), 31)

    def test_duplicate_title_is_not_a_duplicate_request(self):
        base = dict(kind="create", title="值班", due=str(self.day))
        a = self.db.write("test", dict(base, revision=0, request_id="first"))
        b = self.db.write("test", dict(base, revision=1, request_id="second"))
        self.assertNotEqual(a["tasks"][0]["id"], b["tasks"][1]["id"])
        retry = self.db.write("test", dict(base, revision=0, request_id="first"))
        self.assertEqual(len(retry["tasks"]),2)
        with self.assertRaises(Conflict):
            self.db.write("test", dict(base, revision=1, request_id="first"))

    def test_draft_never_uses_the_quoted_speaker(self):
        self.say("朋友说：“我跟你约好明天去公园。”")
        self.assertIsNone(self.state["pending"])
        self.say("同桌说：“我约好今天打球。”我和你约好后天看书")
        self.assertEqual(self.state["pending"]["title"], "看书")
        self.assertFalse(self.state["tasks"])

    def test_moving_a_draft_does_not_move_a_commitment(self):
        self.send("create", title="读书", due=str(self.day))
        self.say("约好明天读书，完成后喝茶")
        self.assertIn("未变", self.say("把今天改成后天"))
        self.assertEqual(self.state["pending"]["due"], "2028-02-29")
        self.say("刚才日期说错了，是后天，其他不变。")
        self.assertEqual(self.state["pending"], dict(title="读书", due="2028-03-01", reward="喝茶"))
        before = self.db.snapshot("test")
        with self.assertRaises(ValueError):
            self.say("日期改成2027-12-31")
        self.assertEqual(before, self.db.snapshot("test"))
        self.send("confirm")
        self.say("日期改成明天")
        self.assertEqual([t["due"] for t in self.state["tasks"]], ["2028-02-28", "2028-03-01"])
        self.say("约好明天练琴，哎，明天说错了，改成后天。")
        self.assertEqual(self.state["pending"], dict(title="练琴", due="2028-03-01", reward=""))

    def test_dated_query_is_local_and_only_reads_open_commitments(self):
        for title, due in (("买花", "2028-02-28"), ("浇水", "2028-02-29"), ("施肥", "2028-02-29")):
            self.send("create", title=title, due=due, reward="看剧")
        self.send("cancel", id=3)
        tasks = self.state["tasks"]
        with patch.object(voice, "respond", side_effect=AssertionError("query reached model")):
            reply = self.say("明天有哪些待办？")
        self.assertIn("浇水", reply)
        for phrase in ("施肥", "买花", "看剧"):
            self.assertNotIn(phrase, reply)
        self.assertEqual(tasks, self.state["tasks"])

    def test_address_is_explicit_scoped_and_never_extracted_from_a_quote(self):
        with patch.dict("os.environ", FIREFLY_BASE_URL=""):
            self.say("同事们都叫我李姐，你以后叫我小桥就好。")
            self.send("new_session")
            self.assertEqual(self.state["nickname"], "小桥")
            for other in ("以后别叫我小树", "同事说，以后叫我小云", "她说：“以后叫我小云。”",
                          "以后叫我八点起床", "以后叫我拿快递", "以后叫我主持会议", "以后叫我去看电影就好",
                          "如果以后叫我小云", "以后叫我起床", "以后叫我去吃饭吧", "以后叫我小晴好吗？"):
                self.say(other)
                self.assertEqual(self.state["nickname"], "小桥", other)
            self.send("persona_preview", name="林岸")
            self.send("persona_adopt")
            self.assertFalse(self.state["nickname"])
        with patch.dict("os.environ", FIREFLY_BASE_URL="https://invalid.example/v1"), \
                patch.object(voice, "_complete", side_effect=AssertionError("nickname reached model")):
            self.assertIn("称呼", self.say("以后叫我朝云吧"))
            self.assertFalse(self.state["nickname"])

    def test_persona_listen_trace_is_not_feedback_or_model_history(self):
        self.send("persona_preview", name="林岸")
        self.send("persona_adopt")
        self.send("set_style", scene="chat", style="ask")
        self.say("这回只听我讲完")
        msg = self.state["messages"][-1]
        trace = msg["trace"]
        self.assertEqual((trace["style"], trace["learnable"], trace["dialogue"]), ("listen", False, False))
        self.assertEqual(self.state["policy"]["chat"], "ask")
        with self.assertRaises(ValueError):
            self.send("feedback", id=msg["id"], style="step")
        self.say("你是AI吗？")
        self.assertNotIn("trace", self.state["messages"][-1])

    def test_request_to_learn_a_rule_needs_confirmation(self):
        self.say("以后每次安排计划，都请先问我有多少时间。记下这个偏好吧。")
        msg = self.state["messages"][-1]
        self.assertEqual(msg["edit_scene"], "plan")
        self.assertIn("确认", msg["content"])
        self.assertEqual(self.state["policy"]["plan"], "step")
        self.send("set_style", scene="plan", style="ask")
        self.send("new_session")
        self.assertEqual(self.state["policy"]["plan"], "ask")

    def test_unresolved_choices_must_not_produce_a_confirmable_composite(self):
        for sentence in ("约好今天去海边，或者约好明天去山里，我还没选。",
                         "约好明天看书，完成后喝茶，或者后天跑步，完成后吃糖",
                         "约好今天吃饭，还是明天看展？", "约好明天交稿或者后天交稿"):
            self.assertIn("选择", self.say(sentence))
            self.assertIsNone(self.state["pending"])
            with self.assertRaises(ValueError):
                self.send("confirm")
        self.say("不是说“约好明天跑步”，这是假设。咱们约好后天带书。")
        self.assertEqual(self.state["pending"], dict(title="带书", due="2028-03-01", reward=""))

    def test_declined_action_after_listen_is_not_a_step_request(self):
        self.send("set_style", scene="stress", style="step")
        for role in ("default", "林岸"):
            if role != "default":
                self.send("persona_preview", name=role)
                self.send("persona_adopt")
            self.say("我很焦虑，先听我说就好，别给我安排下一步。")
            self.assertEqual(self.state["messages"][-1]["trace"]["style"], "listen")
            self.say("先听我讲完，不用安排下一步。现在我想听一个建议。")
            self.assertEqual(self.state["messages"][-1]["trace"]["style"], "step")

    def test_ambiguous_amendments_cannot_confirm_stale_details(self):
        for text in ("那条改一下，今天先看第一章，明天接着看。", "别改标题，把奖励换成咖啡",
                     "改到后天，但是奖励换成喝茶。", "把故事书换成工具书，日期照旧。"):
            with self.subTest(text=text):
                self.say("约好今天看故事书，完成后喝牛奶")
                self.assertIn("编辑草稿", self.say(text))
                self.assertTrue(self.state["pending"]["needs_review"])
                version = self.state["revision"]
                with self.assertRaises(ValueError):
                    self.send("confirm")
                self.assertEqual(self.db.read("test")["revision"], version)
                self.assertFalse(self.state["tasks"])
                self.send("discard")
        self.say("约好今天散步")
        self.say("我今天把头像换成了猫")
        self.assertFalse(self.state["pending"].get("needs_review"))
        self.say("日期改到明天，奖励换成喝茶。")
        self.send("edit_draft", title="散步", due="2028-02-29", reward="喝茶")
        self.assertFalse(self.state["pending"].get("needs_review"))
        self.send("confirm")
        self.assertEqual(self.state["tasks"][0]["reward"], "喝茶")

    def test_slow_renderer_does_not_own_writer_slot(self):
        sibling = Store(self.path)
        self.assertIs(sibling._writer, self.db._writer)
        self.assertIsNot(Store(self.path.with_name("other.db"))._writer, sibling._writer)
        started, release = threading.Event(), threading.Event()

        def render(*args, **kw):
            started.set()
            if not release.wait(8):
                raise RuntimeError("test wait expired")
            return dict(mode="offline", text="我在。", sources=[], warnings=[])

        with patch.object(voice,"respond",side_effect=render), ThreadPoolExecutor(max_workers=2) as pool:
            slow = pool.submit(self.db.write,"test",dict(kind="chat", text="论文怎么开头", revision=0,
                                                         request_id="overlap"))
            try:
                self.assertTrue(started.wait(4))
                other = pool.submit(sibling.write, "other", dict(kind="nickname",name="月",revision=0,
                                                               request_id="overlap"))
                self.assertEqual(other.result(timeout=3)["nickname"],"月")
            finally:
                release.set()
            self.assertEqual(slow.result(timeout=3)["revision"],1)
