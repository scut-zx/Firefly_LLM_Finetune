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
