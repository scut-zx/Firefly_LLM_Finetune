import json
import unittest

from evaluation import policy_stream as sim


class PolicyStreamTests(unittest.TestCase):
    def setUp(self):
        self.profile = {"stress": "listen", "plan": "step", "chat": "ask"}

    def test_prequential_cold_start(self):
        rows = [r for r in sim.replay(self.profile, "stable") if r["scene"] == "stress"]
        self.assertEqual([r["predictions"]["gated"] for r in rows[:3]], ["ask", "ask", "listen"])
        self.assertEqual([r["predictions"]["scene_last"] for r in rows[:2]], ["ask", "listen"])
        self.assertEqual([r["adopted"] for r in rows[:3]], [False, True, False])
        self.assertTrue(all(r["predictions"]["setup_once"] == "listen" for r in rows))

    def test_observation_does_not_change_target(self):
        for condition in ("isolated", "burst"):
            rows = list(sim.schedule(self.profile, condition))
            self.assertTrue(all(truth == self.profile for _, _, truth, _ in rows))
            flips = [(turn, scene) for turn, scene, truth, vote in rows if vote != truth[scene]]
            self.assertEqual(len(flips), 6)

    def test_missing_votes_leave_policies_unchanged(self):
        for row in sim.replay(self.profile, "sparse_drift"):
            if row["vote"] is None:
                self.assertFalse(any(row["edits"].values()))

    def test_drift_is_staggered_and_persistent(self):
        for turn, scene, truth, vote in sim.schedule(self.profile, "drift"):
            for key, old in self.profile.items():
                new = sim.rotate(old) if turn >= sim.FLIP[key] else old
                self.assertEqual(truth[key], new)
            self.assertEqual(vote, truth[scene])

    def test_non_target_scene_is_protected(self):
        for row in sim.replay(self.profile, "isolated"):
            for name in ("scene_last", "gated"):
                self.assertLessEqual(set(row["edits"][name]), {row["scene"]})

    def test_report_matches_fresh_replay_and_denominators(self):
        result = json.loads(json.dumps(sim.report()))
        self.assertEqual(json.loads(sim.REPORT.read_text(encoding="utf-8")), result)
        for key, case in result["conditions"].items():
            self.assertEqual(case["totals"]["turns"], 27 * 21 * 3)
            if key.endswith("drift"):
                for histogram in case["first_hit_lag_histogram"].values():
                    self.assertEqual(sum(histogram.values()), 81)
            for stat in case["metrics"].values():
                self.assertLessEqual(stat["regressive_updates"], stat["wrong_updates"])
                self.assertLessEqual(stat["wrong_updates"], stat["cell_updates"])
                self.assertEqual(stat["hits"], sum(stat[s + "_hits"] for s in sim.SCENES))


if __name__ == "__main__":
    unittest.main()
