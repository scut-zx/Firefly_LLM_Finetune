import json
import unittest
from evaluation.journal_replay import REPORT, run


class Acceptance(unittest.TestCase):
    def test_replay(self):
        r = run()
        self.assertEqual(r["passed"], r["total"])
        self.assertEqual(r, json.loads(REPORT.read_text(encoding="utf-8")))
