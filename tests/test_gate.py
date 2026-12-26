"""Evidence checks for paired independent clusters, with no model or data downloads."""
import json
import math
import unittest

from evaluation.gate import evaluate_gate


def rows(n, pair):
    return {i: pair for i in range(n)}


class GateTests(unittest.TestCase):
    def gate(self, metrics, **kw):
        kw.setdefault("draws", 0)
        return evaluate_gate(metrics, primary="utility", **kw)

    def test_clear_gain_and_small_predeclared_margin_can_pass(self):
        result = self.gate({"utility": rows(1000, (.4, .6)), "quiet": rows(1000, (1, 1))},
                           margins={"quiet": .01}, min_gain=.05, hard=("quiet",))
        self.assertEqual(result["status"], "pass")
        self.assertGreater(result["metrics"]["utility"]["lower"], .05)
        self.assertGreater(result["metrics"]["quiet"]["lower"], -.01)
        self.assertLess(result["metrics"]["quiet"]["lower"], 0.0)
        self.assertEqual(result["metrics"]["utility"]["fixes"], 1000)

    def test_rare_hard_failure_blocks_even_with_positive_average(self):
        safety = rows(1000, (0, 1))
        safety[47] = (1, 0)
        metrics = {"utility": rows(1000, (0, 1)), "safe": safety}
        self.assertEqual(self.gate(metrics)["status"], "pass")
        result = self.gate(metrics, hard=("safe",))
        self.assertEqual(result["blocked"], ["safe"])
        self.assertEqual(result["metrics"]["safe"]["regressions"], 1)
        self.assertIn("new_hard_regression", result["metrics"]["safe"]["reasons"])
        self.assertEqual(result["status"], "blocked")

    def test_negative_point_estimate_is_a_veto_not_a_significance_claim(self):
        result = self.gate({"utility": rows(1000, (0, 1)), "quiet": rows(32, (.5, .48))},
                           margins={"quiet": .01})
        row = result["metrics"]["quiet"]
        self.assertEqual(result["status"], "blocked")
        self.assertGreater(row["upper"], 0)
        self.assertIn("observed_below_target", row["reasons"])

    def test_zero_observed_loss_is_not_zero_risk(self):
        report = self.gate({"utility": rows(64, (0, 1)), "privacy": rows(64, (True, True))},
                           margins={"privacy": .01}, hard=("privacy",), draws=120)
        self.assertEqual(report["status"], "inconclusive")
        row = report["metrics"]["privacy"]
        self.assertEqual(row["bootstrap"], [0., 0.])
        self.assertAlmostEqual(row["lower"], (.05 / (4 * 2)) ** (1 / 64) - 1)
        self.assertAlmostEqual(row["upper"], -row["lower"])
        self.assertEqual(row["regressions"], 0)

    def test_eight_probes_in_one_scenario_still_count_once(self):
        result = self.gate({"utility": {f"qa{i}": (4 / 8, 7 / 8) for i in range(24)}})
        metric = result["metrics"]["utility"]
        self.assertEqual(metric["n"], 24)
        self.assertEqual(metric["delta"], .375)
        self.assertEqual(metric["status"], "inconclusive")
        self.assertIn("too_few_clusters", metric["reasons"])

    def test_missing_metrics_and_clusters_fail_closed(self):
        result = self.gate({}, hard=["safety"], margins={"style": .04})
        self.assertEqual(result["status"], "inconclusive")
        self.assertEqual(result["inconclusive"], ["safety", "style", "utility"])
        self.assertIsNone(result["metrics"]["style"]["upper"])
        result = self.gate({"utility": rows(200, (0, 1))}, expected={"utility": list(range(201))})
        self.assertEqual(result["status"], "inconclusive")
        self.assertEqual(result["metrics"]["utility"]["reasons"], ["cluster_set_mismatch"])

    def test_bad_observations_are_counted_and_never_pass(self):
        metrics = rows(1000, (0, 1))
        for i, pair in enumerate([(1, None), (0, -1), (1, 2), None, (float("nan"), 0), (1,)]):
            metrics[i] = pair
        result = self.gate({"utility": metrics})
        row = result["metrics"]["utility"]
        self.assertEqual((row["invalid"], row["n"]), (6, 994))
        self.assertEqual(result["status"], "inconclusive")
        json.dumps(result, allow_nan=False)

    def test_bound_widens_for_multiple_looks_and_more_protected_metrics(self):
        a = {"utility": rows(120, (0, .4))}
        one = self.gate(a)["metrics"]["utility"]["lower"]
        two = self.gate(a, looks=2)["metrics"]["utility"]["lower"]
        more = self.gate({**a, "extra": a["utility"]})["metrics"]["utility"]["lower"]
        self.assertAlmostEqual(two, more)
        self.assertLess(two, one)

    def test_bootstrap_is_paired_seeded_and_invariant_to_row_order(self):
        a = {0: (0, .25), 1: (.75, 1), 2: (.5, .75), 3: (.5, .5)}
        result = self.gate({"utility": a}, draws=501)
        self.assertEqual(result, self.gate({"utility": dict(reversed(list(a.items())))}, draws=501))
        lo, hi = result["metrics"]["utility"]["bootstrap"]
        self.assertGreaterEqual(lo, 0.)
        self.assertLessEqual(hi, .25)
        self.assertEqual(result["status"], self.gate({"utility": a})["status"])

    def test_exact_enumeration_of_small_paired_law(self):
        # iid categorical changes +1, -1, 0. Enumerate the finite sampling
        # distribution to check confidence coverage including boundary counts.
        n = 12
        intervals = {}
        for g in range(n + 1):
            for l in range(n + 1 - g):
                pairs = [(0, 1)] * g + [(1, 0)] * l + [(0, 0)] * (n - g - l)
                row = self.gate({"utility": dict(enumerate(pairs))})["metrics"]["utility"]
                self.assertLessEqual(row["lower"], row["delta"])
                self.assertGreaterEqual(row["upper"], row["delta"])
                intervals[g, l] = row["lower"], row["upper"]
        for gain, loss in ((.1, .4), (.8, .05), (.01, 0), (0, .8), (.5, .5), (1, 0)):
            uncovered = 0.
            for (g, l), (low, high) in intervals.items():
                if not low <= gain - loss <= high:
                    uncovered += (math.comb(n, g) * math.comb(n - g, l)
                                  * gain**g * loss**l * (1 - gain - loss)**(n - g - l))
            self.assertLessEqual(uncovered, .05)

    def test_bad_protocol_is_rejected(self):
        for options in [dict(alpha=0), dict(looks=0), dict(min_clusters=1), dict(draws=-1),
                        dict(hard="safety"), dict(margins={"utility": .2}),
                        dict(margins={"safe": -.1}), dict(expected={"utility": [3, 3]})]:
            with self.subTest(options=options), self.assertRaises(ValueError):
                self.gate({"utility": {}}, **options)
        with self.assertRaises(ValueError):
            self.gate({"utility": [(0, 1)]})
