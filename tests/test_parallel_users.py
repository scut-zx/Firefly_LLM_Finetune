"""Small live replay, negative controls and accounting for the recorded comparison."""
import json
import sqlite3
import unittest
from unittest.mock import patch

from evaluation import parallel_users as bench


class ParallelUsersTests(unittest.TestCase):
    def check_complete(self, run, users):
        self.assertTrue(run["passed"], run["failures"])
        self.assertEqual(run["sqlite_errors"], [])
        self.assertEqual(run["config"]["users"], users)
        counts = run["summary"]
        writes = 16 * users + users // 2
        self.assertEqual(counts["writes"], writes)
        self.assertEqual(counts["requests"], writes + 9 * users)
        self.assertEqual(counts["statuses"], {"200": writes + 7 * users, "409": 2 * users})
        self.assertEqual(counts["post_ms"]["n"], writes + 7 * users)
        self.assertEqual(counts["render_calls"], users)
        self.assertEqual(counts["verified_journals"], users)
        self.assertLessEqual(counts["overlapping_pairs"], users)
        for name, n in (("pair", 2), ("replay", 4), ("reload", 1), ("open", 1)):
            self.assertEqual(counts["by_kind"][name]["statuses"], {"200": n * users})
        for name in ("changed_body", "erased_retry"):
            self.assertEqual(counts["by_kind"][name]["statuses"], {"409": users})
        self.assertEqual([row["user"] for row in run["final"]], list(range(users)))
        for row in run["final"]:
            variant = row["user"] % 2
            self.assertEqual(row["erased_variant"], variant)
            self.assertEqual(row["revision"], 16 + variant)
            self.assertEqual(row["transitions"], 8 + 4 * variant)
            self.assertEqual(row["receipts"], row["transitions"] + 1)

    def test_loopback_smoke(self):
        self.check_complete(bench.run(2), 2)

    def test_rejects_foreign_marker_even_in_metadata(self):
        visitor = bench.Visitor(0, 0)
        data = {"extra": [{"label": "JRN001B"}]}
        with patch.object(bench, "exchange", return_value=(200, data, "example", 0)):
            with self.assertRaisesRegex(AssertionError, "foreign marker"):
                visitor.request("open")

    def test_busy_is_reported_and_not_retried_away(self):
        def busy(*args):
            raise sqlite3.OperationalError("database is locked")

        with patch.object(bench.Store, "write", busy):
            run = bench.run(2)
        self.assertFalse(run["passed"])
        self.assertEqual(run["summary"]["statuses"], {"200": 2, "503": 2})
        self.assertEqual([err["function"] for err in run["sqlite_errors"]], ["busy"] * 2)
        self.assertEqual(run["summary"]["verified_journals"], 0)

    def test_recorded_comparison(self):
        raw = bench.REPORT.read_text(encoding="utf8")
        self.assertNotIn("ff_journal_", raw)
        self.assertNotRegex(raw, bench.MARKER)
        comparison = json.loads(raw)
        before = comparison["before_fix"]["observed_runs"]
        after = comparison["after_fix"]["observed_runs"]
        self.assertEqual(len(before), len(after))
        self.assertEqual(len(after), 4)
        self.assertTrue(any(not r["passed"] and r["summary"]["statuses"].get("503")
                            and r["sqlite_errors"] for r in before))
        for run in after:
            self.check_complete(run, 20)


if __name__ == "__main__":
    unittest.main()
