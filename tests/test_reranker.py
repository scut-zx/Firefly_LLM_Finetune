"""Offline tests for ordering, training splits and published model accounting."""
import json
import unittest
from importlib.util import find_spec

from evaluation import train_reranker as train
from firefly import rerank


class RerankTest(unittest.TestCase):
    def test_query_normalization_and_score_validation(self):
        columns = dict.fromkeys(rerank.FEATURES, [1., 1., 1.])
        self.assertEqual(rerank.scores(rerank.matrix(columns), dict.fromkeys(columns, 1.)), [0.]*3)
        with self.assertRaises(ValueError):
            rerank.scores([], {"position": 1})
        with self.assertRaises(ValueError):
            rerank.scores([], dict.fromkeys(columns, float("nan")))

    def test_test_topic_never_accepted_by_training(self):
        dev = {(key, "persona"): [] for key in train.corpus.TOPICS}
        with self.assertRaisesRegex(ValueError, "four predeclared"):
            train.train(dev)

    @unittest.skipUnless(find_spec("numpy"), "Optional CPU training dependencies")
    def test_known_positive_and_learned_weights(self):
        x = [(1.,) + (0.,)*7, (-1.,) + (0.,)*7, (0.,)*8]
        result = rerank.fit([(x, 0), (x[::-1], 2)], 0.1)
        self.assertLess(result["loss_after"], result["loss_before"])
        self.assertGreater(result["weights"]["word_bm25"], 0)
        self.assertEqual(result["comparisons"], 4)
        self.assertEqual(rerank.scores(x, result["weights"]),
                         rerank.scores(x[::-1], result["weights"])[::-1])
        with self.assertRaises(ValueError):
            rerank.fit([(x, -1)], 0.1)

    @unittest.skipUnless(find_spec("numpy"), "Optional CPU training dependencies")
    def test_document_permutation_preserves_all_features(self):
        docs = ["tram\nbike", "airport", "taxi"]
        vectors = {"travel": [1., 0.], "tram": [1., 0.], "bike": [0., 1.],
                   docs[0]: [.8, .6], docs[1]: [0., 1.], docs[2]: [-1., 0.]}

        def generate(order):
            word, tri = [train.corpus.Index(order, i).scores("travel") for i in range(2)]
            features = rerank.matrix(rerank.columns("travel", order, vectors, word, tri))
            return dict(zip(order, features))
        self.assertEqual(generate(docs), generate(docs[::-1]))

    def test_published_model_and_scores(self):
        model = json.loads(train.WEIGHTS.read_text(encoding="utf8"))
        report = json.loads(train.OUTPUT.read_text(encoding="utf8"))
        self.assertEqual(model["encoder_sha256"], train.MODEL_SHA)
        self.assertEqual(train.checksum(model), report["bundle_sha256"])
        self.assertEqual(set(model["topics"]), train.corpus.DEV)
        self.assertEqual(tuple(model["weights"]), rerank.FEATURES)
        self.assertEqual(report["train"]["queries"], 3 * report["data"]["kept"]["dev"])
        self.assertLess(report["train"]["loss_after"], report["train"]["loss_before"])
        for view, data in report["views"].items():
            groups, total = data["by_topic"], data["total"]
            self.assertEqual(set(groups), set(train.corpus.TOPICS) - train.corpus.DEV)
            self.assertEqual(train.combine(list(groups.values())), total)
            self.assertEqual(total["n"], report["data"]["kept"]["test"])
            for group in groups.values():
                for method in train.BASELINES:
                    self.assertEqual(group["trained_hit5"] - group[method+"_hit5"],
                                     group[method+"_fixed5"] - group[method+"_broken5"])
