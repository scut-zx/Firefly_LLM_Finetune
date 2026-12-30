"""Draft edits use the same revisioned Store events as the journal UI."""
import tempfile
import unittest
from datetime import date
from pathlib import Path

from firefly.store import Conflict, Store


class DraftEditTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "draft.sqlite3"
        self.today = date(2028, 2, 28)
        self.store = Store(self.path, lambda: self.today)
        self.edit = dict(title="交终稿", due="2028-02-29", reward="散步")

    def send(self, kind, owner="a", **fields):
        revision = self.store.read(owner)["revision"]
        return self.store.write(owner, dict(kind=kind, revision=revision, **fields))

    def test_replacement_clears_reward_and_only_confirm_adds_a_task(self):
        existing = self.send("create", title="打印", due="2028-03-01")["tasks"]
        draft = self.send("chat", text="约好今天交摘要，完成后喝茶")
        self.assertEqual(draft["pending"]["reward"], "喝茶")
        replacement = dict(self.edit, reward="")
        self.send("edit_draft", **replacement)
        saved = Store(self.path, lambda: self.today).read("a")
        self.assertEqual(saved["pending"], replacement)
        self.assertEqual(saved["tasks"], existing)
        confirmed = self.send("confirm")
        self.assertIsNone(confirmed["pending"])
        self.assertEqual(confirmed["tasks"][:-1], existing)
        task = confirmed["tasks"][-1]
        self.assertEqual({key: task[key] for key in replacement}, replacement)
        self.assertEqual(task["status"], "open")

    def test_edit_cannot_recreate_a_discarded_draft(self):
        self.send("chat", text="约好今天交摘要")
        self.send("edit_draft", **self.edit)
        before = self.send("discard")
        self.assertIsNone(before["pending"])
        self.assertEqual(before["tasks"], [])
        with self.assertRaises(ValueError):
            self.send("edit_draft", **self.edit)
        self.assertEqual(self.store.read("a"), before)

    def test_invalid_replacements_leave_state_and_request_id_available(self):
        before = self.send("chat", text="约好今天交摘要，完成后喝茶")
        invalid = [dict(self.edit, **patch) for patch in (
            {"title": "  "}, {"title": "字" * 81}, {"title": 1},
            {"due": "2028-02-30"}, {"due": "明天"}, {"due": None},
            {"reward": "奖" * 61}, {"reward": None}, {"reward": "茶\x00水"},
        )]
        for key in self.edit:
            incomplete = self.edit.copy()
            del incomplete[key]
            invalid.append(incomplete)
        for fields in invalid:
            with self.subTest(fields=fields):
                with self.assertRaises(ValueError) as error:
                    self.send("edit_draft", request_id="edit", **fields)
                self.assertNotIsInstance(error.exception, Conflict)
                self.assertEqual(self.store.read("a"), before)
        limits = dict(self.edit, title="字" * 80, reward="奖" * 60)
        saved = self.send("edit_draft", request_id="edit", **limits)
        self.assertEqual(saved["pending"], limits)
        self.assertEqual(saved["revision"], before["revision"] + 1)

    def test_retry_returns_current_state_and_stale_edit_cannot_overwrite(self):
        draft = self.send("chat", text="约好今天交摘要")
        event = dict(kind="edit_draft", revision=draft["revision"], request_id="edit", **self.edit)
        saved = self.store.write("a", event)
        self.assertEqual(self.store.write("a", event), saved)
        with self.assertRaises(Conflict):
            self.store.write("a", dict(event, request_id="other", title="旧页面"))
        with self.assertRaises(Conflict):
            self.store.write("a", dict(event, revision=saved["revision"], title="复用标识"))
        self.assertEqual(self.store.read("a"), saved)
        confirmed = self.send("confirm")
        self.assertEqual(Store(self.path, lambda: self.today).write("a", event), confirmed)

    def test_expired_draft_can_be_repaired_but_confirmation_rechecks_today(self):
        draft = self.send("chat", text="约好今天交摘要")
        self.today = date(2028, 2, 29)
        with self.assertRaises(ValueError):
            self.send("edit_draft", **dict(self.edit, due="2028-02-28"))
        self.assertEqual(self.store.read("a")["pending"], draft["pending"])
        self.send("edit_draft", **self.edit)
        self.today = date(2028, 3, 1)
        with self.assertRaises(ValueError):
            self.send("confirm")
        state = self.store.read("a")
        self.assertEqual(state["pending"], self.edit)
        self.assertEqual(state["tasks"], [])

    def test_edits_are_scoped_to_active_profile_and_owner(self):
        original = self.send("chat", text="约好今天交摘要")
        other = self.send("chat", owner="b", text="约好明天读书")
        self.send("persona_preview", name="澄海")
        profile = self.send("persona_adopt")["studio"]["active"]
        with self.assertRaises(ValueError):
            self.send("edit_draft", **self.edit)
        draft = self.send("chat", text="约好今天写提纲")
        event = dict(kind="edit_draft", revision=draft["revision"], request_id="edit", **self.edit)
        self.store.write("a", event)
        self.assertEqual(self.store.read("b"), other)
        changed = self.send("edit_draft", owner="b", request_id="edit",
                            title="看展", due="2028-03-01", reward="")
        self.assertEqual(changed["pending"]["title"], "看展")
        restored = self.send("persona_switch", id="default")
        self.assertEqual(restored["pending"], original["pending"])
        self.assertEqual(self.store.write("a", event), restored)
        self.assertEqual(self.send("persona_switch", id=profile)["pending"], self.edit)
