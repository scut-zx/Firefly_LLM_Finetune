"""Standard-library checks. No downloads, credentials, models, or public text fixtures."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from evaluation import public_prefeval as p


class PublicPreferenceTests(unittest.TestCase):
    def test_implicit_views_do_not_expose_target_or_assistant(self):
        row = dict(preference="secret", question="future", explanation="secret", persona="private")
        choice = dict(row, conversation=dict(query="plan", user_selection="train",
                                              assistant_options="secret", assistant_acknowledgment="secret"))
        persona = dict(row, conversation={"10": {"user": "later", "assistant": "secret"},
                                          "2": {"user": "earlier", "assistant": "secret"}})
        self.assertEqual(p.evidence(row, choice, persona), ("secret", "plan\ntrain", "earlier\nlater"))

    @staticmethod
    def fixture(root, mismatch=False, leaked=False):
        for topic in ["alpha", "beta"]:
            for j, folder in enumerate(p.FOLDERS):
                rows = []
                for item in range(3):
                    key = "same" if not item else topic + str(item)
                    q = "what route " + key
                    if j == 3 and mismatch:
                        q = "wrong question"
                    pref = "preference " + key
                    if j == 1 and topic == "alpha" and item == 1:
                        pref = "alternate"
                    if leaked and topic == "beta" and item == 2:
                        pref = "prefix " + q
                    rows.append(dict(question=q, preference=pref,
                                     conversation=dict(query=key, user_selection="train") if j == 1 else
                                     {"0": {"user": "opinion " + key}},
                                     classification_task_options=["w", "x", "y", "z"]))
                path = root / folder / (topic + ".json")
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(rows), encoding="utf8")
        (root / "filtered_inter_turns.json").write_text(json.dumps([{"conversation": [
            dict(role="assistant", content="ignored"), dict(role="user", content="noise")
        ]}]), encoding="utf8")

    def test_cross_split_exclusions(self):
        with TemporaryDirectory() as tmp, patch.object(p, "TOPICS", ["alpha", "beta"]), \
                patch.object(p, "DEV", {"alpha"}):
            self.fixture(Path(tmp), leaked=True)
            groups, noise, audit = p.prepare(Path(tmp))
            self.assertEqual(noise, ["noise"])
            self.assertEqual(audit["filtered"], dict(shared_normalized_field=2, preference_mismatch=1,
                                                     verbatim_query_in_evidence=1))
            self.assertEqual(audit["kept"], dict(dev=1, test=1))
            self.assertEqual(set(groups), {"alpha", "beta"})
            self.fixture(Path(tmp), mismatch=True)
            with self.assertRaisesRegex(ValueError, "Unaligned"):
                p.prepare(Path(tmp))

    def test_no_implicit_network_and_checksum_required(self):
        with TemporaryDirectory() as tmp, patch.object(p, "FILES", ["a.json"]), patch.object(p, "urlopen") as get:
            with self.assertRaises(FileNotFoundError):
                p.cache(Path(tmp))
            get.assert_not_called()
            (Path(tmp) / "a.json").write_bytes(b"[]")
            with self.assertRaisesRegex(ValueError, "fingerprint mismatch"):
                p.cache(Path(tmp))
            get.assert_not_called()

    def test_virtual_index_equals_full_index(self):
        docs = ["lake", "city buses", "lake trail"]
        for col in range(2):
            expected = p.Index(docs, col).scores("lake transit")
            self.assertEqual(expected, p.Index(docs[:-1], col).scores("lake transit", docs[-1]))

    def test_doc_order_and_label_blind_ties(self):
        docs = ["aaaaa", "bbbbb", "ccccc"]
        seen = []
        for order in (docs, docs[::-1]):
            scores = p.rank("zzzzz", [p.Index(order, col) for col in range(2)], order, order.index("aaaaa"))
            seen.append([(order[i], k, tied) for k, i, tied in scores.values()])
        self.assertEqual(seen[0], seen[1])
        self.assertTrue(all(x[2] for x in seen[0]))
        self.assertEqual(p.midranks([0, 1, 1, 1, 2]), [5, 3, 3, 3, 1])

    def test_mcq_scorer_never_uses_file_position(self):
        opts = ["one", "two", "three", "four"]
        for question in ["two", "unrelated"]:
            self.assertEqual(p.predict_option(question, "", opts), p.predict_option(question, "", opts[::-1]))

    def test_public_report_can_be_reaggregated_without_source(self):
        report = json.loads(p.OUTPUT.read_text(encoding="utf8"))
        self.assertEqual(report["revision"], p.REV)
        self.assertEqual(report["file_set_sha256"], p.DIGEST)
        audit = report["audit"]
        self.assertEqual(sum(audit["filtered"].values()) + sum(audit["kept"].values()),
                         audit["rows_per_view"])
        for split, pools in report["splits"].items():
            domains = p.DEV if split == "dev" else set(p.TOPICS) - p.DEV
            for pool, views in pools.items():
                for name, value in views.items():
                    with self.subTest(split=split, pool=pool, view=name):
                        group = value["by_topic"]
                        self.assertEqual(set(group), domains)
                        summary = value["summary"]
                        self.assertEqual(p.aggregate(list(group.values())), summary)
                        self.assertEqual(audit["kept"][split], summary["n"])
                        self.assertEqual(summary["rrf"]["hit5"] - summary["word_bm25"]["hit5"],
                                         summary["fixed5_vs_word"] - summary["broken5_vs_word"])
                        for method in p.METHODS:
                            self.assertTrue(0 <= summary[method]["hit1"] <= summary[method]["hit5"] <= summary["n"])
                        for row in group.values():
                            self.assertEqual(row["candidates"], row["n"] if pool == "same_topic" else 317)

    @unittest.skipUnless(all((p.CACHE / name).is_file() for name in p.FILES), "PrefEval cache not installed")
    def test_cached_snapshot(self):
        self.assertEqual(p.run(), json.loads(p.OUTPUT.read_text(encoding="utf8")))
