"""Reward lookups must keep the selected card, its dates and its status together."""
from copy import deepcopy
from datetime import date
import unittest

from firefly import journal, rewards


TODAY = date(2028, 3, 1)


class RewardQueryTests(unittest.TestCase):
    def setUp(self):
        self.state = journal.initial()
        self.state["tasks"] = [
            dict(id=1, title="跑步", due="2028-02-28", status="done",
                 closed=6, closed_on="2028-02-29", reward="喝牛奶"),
            dict(id=2, title="跑步", due="2028-02-29", status="done",
                 closed=7, closed_on="2028-03-01", reward="吃曲奇"),
            dict(id=3, title="跑步", due="2028-03-02", status="open", reward="喝汽水"),
            dict(id=4, title="跑步热身", due="2028-02-28", status="done",
                 closed=8, closed_on="2028-02-29", reward="喝咖啡"),
            dict(id=5, title="散步", due="2028-02-28", status="cancelled",
                 closed=9, closed_on="2028-02-29", reward="吃馅饼"),
        ]

    def ask(self, text, expected=None):
        original = deepcopy(self.state["tasks"])
        reply = rewards.answer(self.state, text, TODAY)
        self.assertEqual(self.state["tasks"], original)
        self.assertTrue(reply)
        found = [t["reward"] for t in original if t["reward"] and t["reward"] in reply]
        self.assertEqual(found, [expected] if expected else [], reply)
        return reply

    def test_date_role_and_longest_title(self):
        self.ask("昨天那次跑步的奖励是什么？", "吃曲奇")
        self.ask("昨天完成的跑步，说好喝什么？", "喝牛奶")
        self.ask("昨天我刚完成的跑步，奖励是什么？", "喝牛奶")
        self.ask("2028-02-28的跑步奖励是什么？", "喝牛奶")
        self.ask("2月28号那次跑步热身说好喝什么？", "喝咖啡")
        self.assertIn("还没", self.ask("明天那次跑步奖励是什么？"))
        self.assertIn("取消", self.ask("散步的奖励呢？"))

    def test_missing_or_conflicting_dates_do_not_guess(self):
        self.ask("2月30日的跑步热身奖励是什么？")
        self.ask("昨天还是今天完成的跑步热身奖励是什么？")
        self.ask("明天完成的跑步奖励是什么？")
        self.ask("上周的跑步热身说好喝什么？")
        del self.state["tasks"][3]["closed_on"]
        self.ask("昨天完成的跑步热身奖励是什么？")
        self.ask("跑步热身奖励是什么？", "喝咖啡")

    def test_correction_and_unknown_target(self):
        self.ask("不是跑步，我说的是跑步热身的奖励是什么？", "喝咖啡")
        self.ask("不是昨天的跑步，而是前天的跑步，奖励呢？", "喝牛奶")
        self.ask("不是跑步热身，我问的是游泳的奖励呢？")
        self.ask("不是跑步热身，说好喝什么？")
        self.ask("跑步热身和散步的奖励是什么？")
        self.ask("跑步热身和游泳的奖励是什么？")
        self.ask("跑步热身训练的奖励是什么？")
        self.ask("「晨间跑步热身」的奖励是什么？")
        self.ask("游泳说好吃什么？")
        self.ask("另一场的奖励是什么？")
        self.ask("上次说好吃什么？", "喝咖啡")

    def test_clarification_scoped_to_original_ids_and_one_turn(self):
        reply = self.ask("跑步说好吃什么？")
        for token in ("哪", "2028-02-28", "2028-02-29", "2028-03-02"):
            self.assertIn(token, reply)
        self.assertNotIn("_reward_query", journal.public(self.state, TODAY))
        self.ask("我指的是2 月 28 日那次，喝什么来着？", "喝牛奶")
        self.assertIsNone(rewards.answer(self.state, "2月29日那次", TODAY))
        self.ask("跑步的奖励呢？")
        self.ask("昨天完成的", "喝牛奶")
        self.ask("跑步的奖励呢？")
        self.ask("2月29号", "吃曲奇")
        self.ask("跑步的奖励呢？")
        self.assertIsNone(rewards.answer(self.state, "明天聊点什么好？", TODAY))
        self.assertIsNone(rewards.answer(self.state, "2月29号", TODAY))

    def test_generic_and_unknown_queries_do_not_inherit_clarification(self):
        self.ask("跑步的奖励呢？")
        self.ask("上次说好喝什么？", "喝咖啡")
        self.ask("跑步的奖励呢？")
        self.ask("2月28日游泳的奖励呢？")

    def test_same_title_same_day_offers_bounded_one_turn_id_choice(self):
        self.state["tasks"][1]["due"] = self.state["tasks"][0]["due"]
        prompt = self.ask("2月28日跑步的奖励呢？")
        self.assertIn("#1", prompt)
        self.assertIn("#2", prompt)
        self.assertNotIn("#3", prompt)
        self.ask("#2", "吃曲奇")
        self.assertIsNone(rewards.answer(self.state, "#1", TODAY))
        self.ask("2月28日跑步的奖励呢？")
        self.ask("#4")  # Real task outside the offered choices.
        self.assertIsNone(rewards.answer(self.state, "#1", TODAY))

    def test_explicit_completion_day_is_not_unrestricted_recency(self):
        self.state["tasks"][1]["closed"] = 10
        self.ask("上次说好吃什么？", "吃曲奇")
        self.ask("昨天完成的奖励是什么？", "喝咖啡")
        self.ask("前天完成的奖励是什么？")

    def test_intervening_event_expires_the_prompt(self):
        for event in (dict(kind="new_session"), dict(kind="quiet", enabled=True),
                      dict(kind="chat", text="约好明天骑车"),
                      dict(kind="chat", text="我们约定了什么？")):
            with self.subTest(event=event):
                state = deepcopy(self.state)
                journal.apply(state, dict(kind="chat", text="跑步的奖励呢？"), TODAY)
                self.assertEqual(state["_reward_query"], [1, 2, 3])
                journal.apply(state, event, TODAY)
                self.assertNotIn("_reward_query", state)
                self.assertIsNone(rewards.answer(state, "2月29号", TODAY))

    def test_omitted_year_requires_clarification_across_years(self):
        self.state["tasks"][1]["due"] = "2027-02-28"
        reply = self.ask("2月28日的跑步奖励是什么？")
        self.assertIn("2027-02-28", reply)
        self.assertIn("2028-02-28", reply)
        self.ask("2027年2月28日那次", "吃曲奇")

    def test_unrelated_chat_and_reported_question(self):
        for text in ("今晚吃什么？", "我已经完成跑步了", "朋友说“跑步热身的奖励呢？”"):
            self.assertIsNone(rewards.answer(self.state, text, TODAY))
