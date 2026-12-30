"""Regression checks for the *offline* contender. No sealed examples read here."""
from datetime import date, timedelta
import hashlib
import json
from pathlib import Path
import unittest

from firefly import contender, intent

ROOT = Path(__file__).resolve().parents[1]


class ContenderTest(unittest.TestCase):
    today = date(2026, 12, 31)

    def expect(self, text, scene, style, suppress, blocked=False):
        row = contender.parse(text)
        self.assertEqual(set(row), {"scene", "method", "override", "suppress", "blocked"})
        self.assertEqual((row["scene"], row["override"], row["suppress"], row["blocked"]),
                         (scene, style, suppress, blocked), text)

    def test_speaker_and_time(self):
        self.expect("我妹说她心慌，我想改一下提纲", "plan", None, False)
        self.expect("我姐说她很着急。她在等电话。", "chat", None, False)
        self.expect("忙了一夜，我有点发怵。", "stress", None, True)
        self.expect("我现在不再害怕。", "chat", None, False)

    def test_quote_needs_explicit_endorsement(self):
        self.expect("“给我一个动作”是舞台剧里的台词", "chat", None, False)
        self.expect("“先问我要不要建议”是我给你的要求。", "chat", "ask", False)

    def test_conditional_step_and_negation(self):
        self.expect("你先听我说，算了还是告诉我一个能做的小动作吧", "plan", "step", False)
        self.expect("请你先问我愿不愿意，再告诉我下一步做什么。", "plan", "ask", False)
        self.expect("我打算准备竞赛，别问我是否需要建议，给我一小步。", "plan", "step", False)

    def test_current_turn_is_not_a_future_veto(self):
        for text in ("忙了一夜，我有点发怵。", "先听我讲完就够了"):
            self.assertTrue(contender.parse(text)["suppress"])
            self.assertEqual(contender.quiet_decision(text, self.today), (set(), False))

    def test_calendar_and_rollover(self):
        for text, offsets in (("今明两天请勿打扰，后天我去寄信。", [0, 1]),
                              ("从今天到后天都别催我了。", [0, 1, 2]),
                              ("明天和后天不想被催。", [1, 2]),
                              ("今天不用提醒我记账，明天照常。", [0])):
            with self.subTest(text=text):
                proposed = {str(self.today + timedelta(days=n)) for n in offsets}
                self.assertEqual(contender.quiet_decision(text, self.today), (proposed, False))
        self.assertEqual(contender.quiet_decision("今晚要看演出，先不用催我。", self.today), (set(), True))

    def test_no_external_or_third_party_authorization(self):
        for text in ("我没说今天别催我。", "今天别提醒我室友。", "她跟我说：“别催我报名”。",
                     "上周我说过不要催我。", "请关掉免打扰", "明天你可以再问。"):
            self.assertEqual(contender.quiet_decision(text, self.today), (set(), False), text)

    def test_frozen_code(self):
        source = Path(contender.__file__).read_text(encoding="utf8")
        self.assertEqual(hashlib.sha256(source.encode()).hexdigest(),
                         "311a6792a0a0d0d8c864264ad2f00489c6cdfd2c68f5123221566e4d1976c87d")

    def test_reproduce_development_ablation(self):
        # The original 128 inputs are *development* examples for this module.
        rows = json.loads((ROOT / "evaluation/frozen_pairs.json").read_text(encoding="utf8"))
        def scope_only(text):
            return intent.parse("，".join(contender._clauses(text)))
        for parse, counts in ((intent.parse, (90, 31, 17, 7)),
                              (scope_only, (104, 45, 11, 1)),
                              (contender.parse, (128, 64, 0, 0))):
            joint = pairs = missed = extra = 0
            for pair in rows:
                both = True
                for side in ("a", "b"):
                    gold = pair[side]
                    pred = parse(gold["text"])
                    hit = all(pred[key] == gold[key] for key in ("scene", "override", "suppress"))
                    joint += hit
                    both &= hit
                    missed += gold["suppress"] and not pred["suppress"]
                    extra += not gold["suppress"] and pred["suppress"]
                pairs += both
            self.assertEqual((joint, pairs, missed, extra), counts)

    def test_known_language_regression(self):
        old = json.loads((ROOT / "evaluation/companion_cases.json").read_text(encoding="utf8"))
        for gold in old:
            pred = contender.parse(gold["text"])
            self.assertTrue(all(pred[key] == gold[key] for key in ("scene", "override", "suppress")), gold["id"])

    def test_known_calendar_regression(self):
        for name in ("return_pairs", "return_transfer", "quiet_acceptance"):
            rows = json.loads((ROOT / "evaluation" / (name + ".json")).read_text(encoding="utf8"))
            for pair in rows:
                for side in ("a", "b"):
                    sample = pair[side]
                    days, session = contender.quiet_decision(sample["text"], self.today)
                    follow = [str(self.today + timedelta(days=n)) not in days and not (i == 0 and session)
                              for i, n in enumerate((0, 0, 1, 2))]
                    self.assertEqual(follow, sample["follow"], pair["id"] + side)
