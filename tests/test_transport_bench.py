"""Check HTTP effects and report accounting without pinning machine latency."""
import json
import unittest

from evaluation import transport_bench as bench


class TransportBenchTests(unittest.TestCase):
    def check_invariants(self, run):
        n, k = run["config"]["rounds"], run["config"]["fanout"]
        for s in bench.SCENARIOS:
            for p in bench.PATHS:
                with self.subTest(scenario=s, path=p):
                    results = run["summary"][s][p]
                    rows = run["trials"][s][p]
                    self.assertEqual(n, len(rows))
                    self.assertEqual(results, bench.summarize(rows))
                    unique = n * (k if s == "different_owners" else 1)
                    self.assertEqual(results["commits"], unique)
                    self.assertEqual(results["decision_checks"], unique)
                    self.assertEqual(results["disconnected"], n if s == "lost_reply" else 0)
                    if p == "with_request_id" or s == "different_owners":
                        successes = n if s == "lost_reply" else n * k
                        self.assertEqual(results["statuses"], {"200": successes})
                        self.assertEqual(results["render_calls"], unique)
                    elif s == "burst":
                        self.assertEqual(results["statuses"], {"200": n, "409": n * (k - 1)})
                        # Some requests may arrive only after the winner commits.
                        self.assertLessEqual(n, results["render_calls"])
                        self.assertLessEqual(results["render_calls"], n * k)
                    else:
                        self.assertEqual(results["statuses"], {"409": n})
                        self.assertIsNone(results["success_ms"])
                        self.assertEqual(results["render_calls"], n)

    def test_http_replay(self):
        self.check_invariants(bench.run(rounds=1))

    def test_report_accounting(self):
        for path in (bench.REPORT, bench.REPORT.with_name("transport_final.json")):
            run = json.loads(path.read_text(encoding="utf8"))
            self.assertGreaterEqual(run["config"]["rounds"], 10)
            self.check_invariants(run)

    def test_nearest_rank(self):
        self.assertEqual(bench.percentile_ms(list(range(20, 0, -1))),
                         {"n": 20, "p50": 10, "p95": 19})
        self.assertIsNone(bench.percentile_ms([]))
