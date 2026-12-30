"""Regression checks for the generated journal histories and their oracle."""
import json
import unittest
from datetime import timedelta
from unittest.mock import patch

from evaluation import state_properties as sp
from firefly.store import Store


class StatePropertiesTests(unittest.TestCase):
    def test_reproduce_current_report_without_git_or_network(self):
        result = sp.run()
        self.assertFalse(any(result["boundary_failures"].values()), result["boundary_failures"])
        for row in result["runs"]:
            self.assertIsNone(row["failure"], row)
            self.assertEqual(row["attempted_turns"], sp.STEPS)
            self.assertEqual(sum(row["outcomes"].values()), sp.STEPS + result["setup_per_seed"])
        self.assertEqual(set(result["outcomes"]), {"commit", "replay", "conflict", "invalid"})
        self.assertEqual(set(result["return_cues"]), {"silent", "follow"})
        self.assertEqual(sum(result["actions"].values()), result["outcomes"]["commit"])
        archive = json.loads((sp.ROOT / "reports/state_properties.json").read_text(encoding="utf-8"))
        self.assertEqual(archive["current"], result)
        self.assertEqual(archive["baseline"]["commit"], sp.BASE)

    def test_reopen_and_retry_across_owners_and_same_name_profiles(self):
        with sp.isolated(disk=True) as (store, clock):
            left, right = (sp.Replay(store, clock, name) for name in ("left", "right"))
            for x in (left, right):
                x.add(1)
                x.send("chat", text="记住：" + x.owner)
                x.send("chat", text="约好明天去运动")
                x.send("chat", text="约好明天跳舞")  # The trial already appended a message before failing.
                x.send("confirm")
                x.add(2)
            clock[0] += timedelta(days=2)
            left.store = right.store = Store(store.path, lambda: clock[0])
            left.send("retry", index=2)
            left.send("persona_switch", id="p2")
            left.send("erase", confirm=True)
            left.send("retry", index=2)
            left.send("nickname", name="新数据")
            left.send("retry", index=8)
            right.send("persona_switch", id="p2")
            right.send("retry", index=2)
            self.assertEqual("right", right.before["memo"])
            self.assertEqual("去运动", right.before["tasks"][0]["title"])
            self.assertEqual("新数据", left.before["nickname"])

    def test_checker_detects_false_positive_follow_and_mutated_plan(self):
        with sp.isolated() as (store, clock):
            def corrupt(owner, event):
                view = original(owner, event)
                if event["kind"] == "chat":
                    view["messages"][-1]["trace"]["follow"] = True
                elif event["kind"] == "plan_pause":
                    view["mission"]["steps"][0]["text"] = "不应被替换"
                return view

            original = store.write
            with patch.object(store, "write", side_effect=corrupt):
                with self.assertRaisesRegex(AssertionError, "return cue"):
                    sp.Replay(store, clock).send("chat", text="我回来啦")
                plan = sp.Replay(store, clock, "another")
                plan.send("plan_draft", title="口语练习")
                plan.send("plan_accept")
                with self.assertRaisesRegex(AssertionError, "plan not replaced"):
                    plan.send("plan_pause")
