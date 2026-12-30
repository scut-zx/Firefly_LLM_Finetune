import json
import random
import unittest
from evaluation import recursive_memory as exp
from firefly import evolver as ev
from firefly.routing import DEFAULT
from evaluation.drift import predict


class RecursiveTests(unittest.TestCase):
    def test_bounded_mutation_and_refusal(self):
        rng = random.Random(332)
        x = ev.SEED_RULE
        for _ in range(80):
            child = ev.propose(x, x, [], rng)
            self.assertEqual(ev.checked(child), child)
            self.assertEqual(sum(a != b for a, b in zip(child, x)), 1)
            x = child
        with self.assertRaises(ValueError):
            ev.propose((0,)*5, x, [], rng)
        with self.assertRaises(ValueError):
            ev.remember((4,)*5, (8,)*5, 2)

    def test_real_selector_and_prediction_order(self):
        for scene in DEFAULT:
            votes = ["step", "step", None, "ask", "ask", "listen", "listen", None, "step"]
            for k in (3,8):
                path = list(ev.replay((k,)*5, scene, votes))
                self.assertEqual(path[0][0], DEFAULT[scene])
                reference = list(predict(scene, votes))
                for (before, after), (predictions, updates) in zip(path, reference):
                    old = predictions["fixed_"+str(k)]
                    self.assertEqual((before, after), (old, updates.get("fixed_"+str(k), old)))

    def test_resets_and_no_future_labels(self):
        d = exp.family(501, True)
        profile, records = exp.train(ev.SEED_RULE, d["support"], d["seed"])
        d["query"][0]["labels"] = ["step"]*44
        self.assertEqual((profile, records), exp.train(ev.SEED_RULE, d["support"], d["seed"]))
        self.assertEqual(len(records), exp.INNER)
        self.assertEqual(next(ev.replay(profile, "stress", ["listen"]))[0], DEFAULT["stress"])

    def test_self_application_trace(self):
        report = json.loads(exp.REPORT.read_text(encoding="utf8"))
        trained, log = exp.evolve([exp.family(exp.META_SEED + i) for i in range(8)])
        self.assertEqual(log, report["lineage"])
        self.assertEqual(list(trained), report["evolved_rule"])
        self.assertTrue(any(g["accepted"] for g in log[:-1]))
        for g, following in zip(log,log[1:]):
            self.assertEqual(g["next_rule"],following["parent"])
            self.assertEqual(len(g["candidates"]),exp.CHILDREN)
            self.assertGreaterEqual(following["before"],g["before"])
        self.assertEqual(report["decision"]["status"], "blocked")
        tasks = [exp.family(exp.TEST_SEED + i, True) for i in range(exp.CASES)]
        self.assertEqual(exp.digest(tasks),report["transfer_hash"])
        self.assertEqual(len({t["seed"] for t in tasks}),exp.CASES)
