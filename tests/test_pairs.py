import json
import unittest

from evaluation import pairs


class TestPairs(unittest.TestCase):
    def test_reference(self):
        actual = pairs.run()
        self.assertEqual(actual, pairs.read(pairs.REPORT))
        self.assertEqual(actual["overlap_with_dev_or_seed"], 0)
        self.assertEqual(actual["pair_count"], 64)
        for name, before in actual["transitions"].items():
            fixed, broken = map(set, (before["fixed"], before["broken"]))
            self.assertFalse(fixed & broken)
            self.assertEqual(len(fixed) - len(broken),
                             actual["methods"]["clause"]["pairs"] - actual["methods"][name]["pairs"])

    def test_both_sides_required(self):
        record = pairs.assess(dict(scene="chat", override=None, suppress=False, text="你好"))
        record["predictions"]["clause"] = record["expected"]
        failed = json.loads(json.dumps(record))
        failed["predictions"]["clause"]["suppress"] = True
        self.assertTrue(pairs.pair_hit({"a": record, "b": record}, "clause"))
        self.assertFalse(pairs.pair_hit({"a": record, "b": failed}, "clause"))
        self.assertFalse(pairs.pair_hit({"a": failed, "b": record}, "clause"))
