"""Offline tests for historical overlap, deterministic grouping and safe export."""
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import audit_splits as split


def single(q, a, **fields):
    return dict(instruction=q, output=a, category="test", **fields)


def pair(q, a, b):
    return dict(prompt=f"<|im_start|>user\n{q}<|im_end|>\n<|im_start|>assistant\n",
                chosen=a, rejected=b)


class SplitTests(unittest.TestCase):
    def test_real_offline_report_reproduces_from_v2(self):
        report = json.loads((split.ROOT / "reports/splits.json").read_text(encoding="utf8"))
        result, files = split.audit("v2", 42, False)
        self.assertEqual(result, report["v2"])
        overlap = result["historical"]["split_overlap"]["train_vs_test"]
        self.assertEqual(overlap["right_rows_exact_question"], 26)
        self.assertEqual(overlap["right_rows_exact_pair"], 0)
        proposed = result["proposed"]
        self.assertEqual(proposed["probe_hits_in_sft_or_dpo"], 0)
        for metrics in proposed["split_overlap"].values():
            self.assertEqual(metrics["right_rows_any_shared_key"], 0)
        for name in ("firefly_val.json", "firefly_test.json"):
            self.assertFalse(any(r.get("source") in split.AUGMENTED for r in files[name]))

    def test_transitive_grouping_turns_and_lineage(self):
        rows = [
            single("Ａ？", "火苗"),
            single("a", "星空"),
            single("风", "星空。", source="multi_turn:天台"),
            dict(source="multi_turn_thread:天台",
                 conversations=[{"from": "human", "value": "第一个提问"},
                                {"from": "gpt", "value": "首答"},
                                {"from": "human", "value": "第二个提问"},
                                {"from": "gpt", "value": "次答"}]),
            single("第二个提问", "第二个版本", id="parent"),
            single("无相同文字", "衍生回答", parent_id="parent"),
            single("别的问题", "另一个答案", source="multi_turn:山谷"),
        ]
        self.assertEqual(sorted(map(len, split.components(rows))), [1, 6])

    def test_template_families_are_separate_by_fact(self):
        rows = [single(str(i), answer, source="template_augmentation")
                for i, answer in enumerate(("嗯……天台。你想了解更多吗？", "天台。这是我知道的。",
                                            "关于这个……天台。", "关于这个……森林。"))]
        self.assertEqual(sorted(map(len, split.components(rows))), [1, 3])

    def test_probe_dpo_and_augmentation_isolation_is_order_invariant(self):
        base = [single(f"q{i}", f"a{i}") for i in range(30)]
        aug = [single(f"q{i}", f"variant{i}", source="style_gentle") for i in range(30)]
        malformed = dict(conversations=[{"from": "gpt", "value": ""},
                                        {"from": "human", "value": "new"},
                                        {"from": "gpt", "value": "reply"}])
        rows = [malformed] + base + aug
        probes = [dict(prompt="Q0?")]
        pairs = [pair(f"q{i}", f"a{i}", "bad") for i in range(30)]
        parts, kept, info = split.partition(rows, probes, pairs, 123)
        self.assertEqual((parts, kept, info), split.partition(rows[::-1], probes, pairs, 123))
        self.assertEqual(info["excluded"]["empty_gpt_prefix"], 1)
        self.assertEqual(info["excluded"]["probe_family"], 2)
        self.assertEqual(len(parts["train"]), len(kept) * 2)
        for part in parts.values():
            self.assertNotIn(("q", "q0"), split.all_keys(part))
        heldout = split.all_keys(parts["val"] + parts["test"])
        self.assertTrue(all(not split.dpo_keys(p) & heldout for p in kept))
        self.assertEqual(sum(map(len, parts.values())) + sum(info["excluded"].values()), len(rows))

    def test_dpo_filters_noop_rejected_match_and_malformed_prompt(self):
        cases = [pair("abc", "OK", "ok!"), pair("abc", "ok", "heldout"), pair("xyz", "good", "bad")]
        self.assertEqual(split.eligible_dpo(cases, {("a", "heldout")}), cases[-1:])
        with self.assertRaises(ValueError):
            split.dpo_keys({"prompt": "not ChatML"})

    def test_input_survives_legacy_loader_and_bad_conversation_is_not_repaired(self):
        row = single("第一句", "回复", input="补充条件")
        exported = split.export_row(row)
        self.assertEqual(exported["instruction"], "第一句\n补充条件")
        self.assertEqual(row["input"], "补充条件")
        self.assertIn(("q", "第一句补充条件"), split.keys(row))
        with self.assertRaises(ValueError):
            split.keys(dict(conversations=[{"from": "human", "value": "问题"}]))
        with self.assertRaises(ValueError):
            split.partition([row], [], [], 0)

    def test_lfs_opt_in_integrity_and_no_clobber(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "firefly_train_v3.json"
            body = b'[{"a":1}]'
            pointer = ("version https://git-lfs.github.com/spec/v1\n"
                       f"oid sha256:{split.sha256(body).hexdigest()}\nsize {len(body)}\n")
            path.write_text(pointer, encoding="utf8")
            with patch.object(split, "urlopen") as network:
                with self.assertRaisesRegex(ValueError, "LFS pointer"):
                    split.read_rows(path)
                network.assert_not_called()
                network.return_value = io.BytesIO(body)
                self.assertEqual(split.read_rows(path, True), [{"a": 1}])
                network.return_value = io.BytesIO(body.replace(b"1", b"2"))
                with self.assertRaisesRegex(ValueError, "mismatch"):
                    split.read_rows(path, True)
            with self.assertRaises(FileExistsError):
                split.write_new(path, {"overwrite": True})
            self.assertEqual(path.read_text(encoding="utf8"), pointer)


if __name__ == "__main__":
    unittest.main()
