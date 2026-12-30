"""Regression examples captured before running new held-out action pairs."""
import os
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from firefly.store import Store


class Contracts(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, FIREFLY_BASE_URL="")
        env.start()
        self.addCleanup(env.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.start = self.now = date(2026, 12, 31)
        self.db = Store(Path(tmp.name) / "test.sqlite", lambda: self.now)
        self.owner = "first"
        self.send("quiet", enabled=False)
        self.send("create", title="修改简历", due=str(self.start))

    def send(self, kind, **kwargs):
        return self.db.write(self.owner, dict(kind=kind, revision=self.db.read(self.owner)["revision"], **kwargs))

    def chat(self, text):
        return self.send("chat", text=text)["messages"][-1]

    def returns(self, expected):
        for offset, target in enumerate(expected):
            self.now = self.start + timedelta(days=offset)
            self.send("new_session")
            message = self.chat("早上好")
            self.assertEqual("修改简历" in message["content"], target)
            self.assertEqual(message["trace"]["follow"], target)

    def test_reverse_dates(self):
        self.chat("明天别催我，今天照常")
        self.returns([True, False, True])

    def test_today_only(self):
        self.chat("今天别催我，明天可以提醒我")
        self.returns([False, True, True])

    def test_multiple_days_and_explicit_revocation(self):
        self.chat("明天别催我，后天也别催我")
        self.assertEqual(self.db.read(self.owner)["quiet_dates"], ["2027-01-01", "2027-01-02"])
        self.send("quiet", enabled=True)
        self.send("quiet", enabled=False)
        self.send("unmute_date", day="2027-01-02")
        with self.assertRaises(ValueError):
            self.send("unmute_date", day="2027-01-02")
        self.returns([True, False, True])

    def test_quote_and_negation(self):
        for text in ("朋友跟我说“今天别催我”，我回来了。", "我没说今天别催我", "不是让你明天别催我"):
            self.chat(text)
            self.assertFalse(self.db.read(self.owner)["quiet_dates"])
            self.assertFalse(self.db.read(self.owner)["quiet"])
        self.returns([True, True])

    def test_standing_mute_survives_positive_text(self):
        self.send("quiet", enabled=True)
        self.chat("明天照常提醒我")
        self.returns([False, False])

    def test_mute_off_must_not_activate_mute_or_grant_permission(self):
        for enabled in (False, True):
            self.send("quiet", enabled=enabled)
            for text in ("关闭免打扰", "请取消免打扰", "我不要免打扰了"):
                self.assertIn("设置没有变化", self.chat(text)["content"])
                self.assertEqual(self.db.read(self.owner)["quiet"], enabled)
                self.assertFalse(self.db.read(self.owner)["quiet_dates"])

    def test_recipient_and_scope(self):
        self.chat("今天先别催他，明天别催我")
        self.returns([True, False])

    def test_adjacent_day_specifier(self):
        self.chat("今天，不要催我")
        self.returns([False, True])

    def test_scope_with_explicit_style(self):
        msg = self.chat("今天别催我，直接说第一步")
        self.assertIn("2026-12-31", msg["content"])
        self.assertEqual(msg["trace"]["style"], "step")
        self.assertFalse(msg["trace"]["learnable"])
        self.assertFalse(msg["trace"]["dialogue"])
        self.returns([False, True])

    def test_ask_does_not_become_listen_or_mute(self):
        answer = self.chat("不要直接说第一步，先问我想不想听建议")
        self.assertIn("？", answer["content"])
        self.assertEqual(answer["trace"]["style"], "ask")
        self.assertTrue(self.chat("我回来啦")["trace"]["follow"])

    def test_unknown_time_is_not_persisted(self):
        self.assertIn("未变", self.chat("下周一不要催我")["content"])
        self.assertEqual(self.db.read(self.owner)["quiet_dates"], [])
        self.assertFalse(self.db.read(self.owner)["quiet"])

    def test_manual_date_is_idempotent_and_does_not_change_general_permission(self):
        self.send("mute_date", day="2027-01-01")
        for value in ("2027-01-01", "2026-12-30", "2026-02-31"):
            with self.assertRaises(ValueError):
                self.send("mute_date", day=value)
        self.returns([True, False, True])
