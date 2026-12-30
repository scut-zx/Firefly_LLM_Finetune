"""Offline goals, opt-in model boundaries and resumable Store integration."""
import copy
import json
import os
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from firefly import mission, voice
from firefly.store import Conflict, Store

START = date(2027, 1, 1)
STEPS = ["选择一个案例", "写下对照条件", "整理结果图"]
GOOD = json.dumps({"steps": STEPS})
REVIEW = json.dumps({"approved": True, "review": "步骤可操作，建议保留对照。"})


class MissionTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, FIREFLY_BASE_URL="http://127.0.0.1:7860/v1",
                         FIREFLY_MODEL="planner", FIREFLY_REVIEW_MODEL="critic",
                         FIREFLY_API_KEY="do-not-send-in-body")
        env.start()
        self.addCleanup(env.stop)
        complete = patch.object(voice, "_complete", side_effect=AssertionError("No model requested"))
        self.api = complete.start()
        self.addCleanup(complete.stop)
        self.state = {"revision": 99, "nickname": "私有甲", "messages": [{"content": "私有会话"}],
                      "tasks": [{"title": "私有任务"}]}

    def action(self, kind, **params):
        other = {k: copy.deepcopy(v) for k, v in self.state.items() if k != "mission"}
        mission.apply(self.state, dict(kind="plan_" + kind, **params), START)
        self.assertEqual({k: v for k, v in self.state.items() if k != "mission"}, other)
        return self.state["mission"]

    def illegal(self, kind, **params):
        original = copy.deepcopy(self.state)
        with self.assertRaises(ValueError):
            self.action(kind, **params)
        self.assertEqual(self.state, original)

    def test_initial_draft_is_not_authority(self):
        self.illegal("accept")
        p = self.action("draft", title="面试准备")
        self.assertEqual((p["status"], p["version"], p["steps"]), ("draft", 0, []))
        self.assertEqual(p["draft"]["mode"], "offline")
        self.assertEqual(p["draft"]["calls"], 0)
        for action in ("cancel", "step", "pause", "resume", "draft", "revise"):
            self.illegal(action)
        self.assertIsNone(self.action("discard"))
        self.illegal("accept")
        self.api.assert_not_called()

    def test_manual_progress_no_skip_and_revision_retains_evidence(self):
        self.action("draft", title="复现论文")
        p = self.action("accept")
        self.assertEqual(p["version"], 1)
        self.illegal("draft", title="新目标")
        self.illegal("step", evidence="越级", index=2)
        self.illegal("step", evidence="   ")
        p = self.action("step", evidence="已写下假设")
        self.action("pause")
        self.illegal("step", evidence="暂停中")
        draft = self.action("revise", instruction="精简为两步，每次 15 分钟")
        self.assertEqual(len(draft["draft"]["texts"]), 2)
        self.assertIn("15", draft["draft"]["texts"][0])
        self.assertEqual(draft["steps"], p["steps"])
        self.illegal("resume")
        self.assertEqual(self.action("discard")["steps"], p["steps"])
        self.action("revise", instruction="精简为两步")
        p2 = self.action("accept")
        self.assertEqual((p2["status"], p2["version"]), ("paused", 2))
        self.assertEqual(p2["steps"][0], p["steps"][0])
        self.assertEqual(len(p2["steps"]), 3)
        self.illegal("step", evidence="暂停中")
        self.action("resume")
        self.action("step", evidence="演练完成")
        self.assertEqual("done", self.action("step", evidence="保留结论")["status"])
        self.illegal("step", evidence="多余")
        self.illegal("revise", instruction="再加一项")
        self.assertEqual(self.action("draft", title="新目标")["steps"], [])
        self.api.assert_not_called()

    def test_cancellation_and_history_retention(self):
        self.action("draft", title="整理旅行手账")
        self.action("accept")
        self.action("step", evidence="准备了票据")
        for _ in range(18):
            self.action("pause")
            self.action("resume")
        p = self.action("cancel")
        self.assertEqual((p["status"], len(p["history"])), ("cancelled", 30))
        self.assertEqual(p["steps"][0]["evidence"], "准备了票据")
        self.illegal("resume")
        self.illegal("step", evidence="不允许")
        self.assertEqual("draft", self.action("draft", title="下一个目标")["status"])

    def test_bounded_splitting(self):
        self.action("draft", title="学习统计")
        self.action("accept")
        for n in range(12):
            self.action("revise", instruction="改成5步")
            p = self.action("accept")
            self.assertTrue(n < len(p["steps"]) <= 12)
            self.assertEqual(n, sum(bool(s["evidence"]) for s in p["steps"]))
            self.assertEqual(len(p["steps"]), len({s["text"] for s in p["steps"]}))
            after = self.action("step", evidence=f"证据 {n}")
        self.assertEqual(after["status"], "done")

    def test_bad_fields_and_unknown_action(self):
        for title in ([], "", " ", "x"*81, "\0", "\ud800"):
            self.illegal("draft", title=title)
        self.illegal("draft", title="学习", mode="auto")
        self.illegal("draft", title="学习", status="done")
        self.illegal("draft", title="学习", endpoint="remote")
        self.illegal("bootstrap")
        self.action("draft", title="x"*80)
        self.action("accept")
        self.illegal("revise", instruction="")
        self.illegal("revise", instruction="x"*301)
        self.illegal("step", evidence="x"*501)
        self.action("step", evidence="x"*500)

    def test_single_and_second_opinion(self):
        self.api.side_effect = [GOOD, REVIEW]
        p = self.action("draft", title="做一次实验", mode="review")
        draft = p["draft"]
        self.assertEqual((draft["mode"], draft["calls"], draft["texts"]), ("review", 2, STEPS))
        self.assertIn("对照", draft["review"])
        first, second = [json.loads(a.args[1]) for a in self.api.call_args_list]
        self.assertEqual([first["model"], second["model"]], ["planner", "critic"])
        self.assertNotIn("steps", json.loads(first["messages"][-1]["content"]))
        self.assertEqual(json.loads(second["messages"][-1]["content"])["steps"], STEPS)
        self.assertNotIn("tools", first)
        self.assertFalse(second["stream"])
        self.assertFalse(p["steps"])
        self.assertTrue(all(not x["evidence"] for x in self.action("accept")["steps"]))

    def test_replanning_does_not_expose_personal_history(self):
        self.api.side_effect = [GOOD, '{"steps":["检查图例与标注"]}', REVIEW]
        p = self.action("draft", title="复现论文", mode="single")
        self.assertEqual(p["draft"]["calls"], 1)
        self.action("accept")
        self.action("step", evidence="私有证据")
        p = self.action("revise", instruction="集中核图", mode="review")
        self.assertEqual(p["draft"]["mode"], "review")
        for call in self.api.call_args_list[1:]:
            request = json.loads(call.args[1])
            raw = request["messages"][-1]["content"]
            data = json.loads(raw)
            self.assertNotIn("私有", raw)
            self.assertNotIn("do-not-send", raw)
            self.assertNotIn(STEPS[0], raw)
            self.assertEqual(data["completed_count"], 1)
            self.assertEqual(data["pending"], STEPS[1:])
        result = self.action("accept")
        self.assertEqual(result["steps"][0]["evidence"], "私有证据")
        self.assertEqual(result["steps"][1]["text"], "检查图例与标注")

    def test_unapproved_or_malformed_reviews_never_release_plan(self):
        for bad in (dict(approved=False, review="内容相似"),
                    dict(approved="true", review="通过"),
                    dict(approved=True, review="通过", evidence="私自确认"),
                    dict(approved=True, review="")):
            self.api.side_effect = [GOOD, json.dumps(bad)]
            m = self.action("draft", title="学习", mode="review")
            self.assertEqual(m["draft"]["mode"], "fallback")
            self.assertEqual(m["draft"]["calls"], 2)
            self.assertNotEqual(m["draft"]["texts"], STEPS)
            self.assertEqual(m["steps"], [])
            self.action("discard")

    def test_bad_plan_falls_back_before_review(self):
        replies = [
            '{"steps":[],"steps":["a","b","c"]}', '{', '[]', None, TimeoutError("private detail"),
            json.dumps({"steps": STEPS, "evidence": "伪造"}),
            json.dumps({"steps": STEPS, "tool_calls": []}),
        ] + [json.dumps({"steps": seq}) for seq in (
            ["a", "b"], ["a", "A！", "c"], ["a", "b", "x"*121],
            ["我已替你完成", "b", "c"], ["a", "b", 3], ["a", "b", "powershell something"]) ]
        for value in replies:
            self.api.side_effect = [value]
            p = self.action("draft", title="画画", mode="review")
            self.assertEqual((p["draft"]["mode"], p["draft"]["calls"]), ("fallback", 1))
            self.assertNotIn("private detail", str(p))
            self.action("discard")

    def test_local_default_and_pii_guard(self):
        for title in ("写信给 demo@example.org", "项目 token=abcd"):
            p = self.action("draft", title=title, mode="review")
            self.assertEqual((p["draft"]["mode"], p["draft"]["calls"]), ("fallback", 0))
            self.action("discard")
        with patch.dict(os.environ, FIREFLY_BASE_URL=""):
            p = self.action("draft", title="项目", mode="single")
            self.assertEqual((p["draft"]["mode"], p["draft"]["calls"]), ("fallback", 0))
        self.api.assert_not_called()

    def test_same_model_fresh_context_and_legacy_body(self):
        self.api.side_effect = [GOOD, REVIEW]
        with patch.dict(os.environ, FIREFLY_MODEL="", FIREFLY_REVIEW_MODEL=""):
            draft = self.action("draft", title="学习", mode="review")["draft"]
        self.assertEqual(draft["mode"], "review")
        self.assertTrue(draft["warnings"])
        for call in self.api.call_args_list:
            payload = json.loads(call.args[1])
            self.assertEqual(payload["model"], "firefly-assistant")
            self.assertFalse(payload["use_rag"])
            self.assertFalse(payload["enable_validation"])
            self.assertEqual([m["role"] for m in payload["messages"]], ["user"])

    def test_cross_session_restart_erase_replay(self):
        self.api.side_effect = [GOOD, REVIEW]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "journal.sqlite3"
            db = Store(path, lambda: START)
            event = dict(kind="plan_draft", title="准备面试", mode="review",
                         request_id="mission-01", revision=0)
            result = db.write("a", event)
            self.assertEqual(result, db.write("a", event))
            self.assertEqual(self.api.call_count, 2)
            db.write("a", dict(kind="plan_accept", revision=1))
            db.write("a", dict(kind="plan_step", revision=2, evidence="证据"))
            db.write("a", dict(kind="new_session", revision=3))
            resume = Store(path, lambda: START + timedelta(days=7))
            self.assertIsNone(resume.read("b")["mission"])
            plan = resume.read("a")["mission"]
            self.assertEqual(plan["steps"][0]["evidence"], "证据")
            self.assertEqual(plan["status"], "active")
            with self.assertRaises(Conflict):
                resume.write("a", dict(kind="plan_cancel", revision=2))
            self.assertIsNone(resume.write("a", dict(kind="erase", revision=4, confirm=True))["mission"])
            with self.assertRaises(Conflict):
                resume.write("a", event)
            self.assertEqual(self.api.call_count, 2)
