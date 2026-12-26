import json
import tempfile
import unittest
from pathlib import Path

from scripts.audit_preferences import audit, main


def pair(prompt, chosen="一起散步", rejected="今晚留步", **kwargs):
    return dict(prompt=prompt, chosen=chosen, rejected=rejected, **kwargs)


class PreferenceAuditTests(unittest.TestCase):
    def test_normalizes_chatml_and_protects_earlier_turns(self):
        prompt = ("<|im_start|>system\nA<|im_end|>\n"
                  "<|im_start|>user\nＡＢ c？<|im_end|>\n"
                  "<|im_start|>assistant\n好<|im_end|>\n"
                  "<|im_start|>user\n继续<|im_end|>\n<|im_start|>assistant\n")
        result = audit([pair(prompt)], {"new": [{"instruction": "abc!"}]})
        self.assertEqual(result["rows"][0]["overlap"], ["new"])
        self.assertEqual(result["review_indices"], [])

    def test_empty_invalid_and_incomplete_rows_fail_closed(self):
        rows = [None, {}, pair("!!"), pair("题", rejected=None),
                pair("问", needs_generation=True), pair("问", chosen="　"),
                pair("<|im_start|>user\n缺结束符"), pair("例", "好的。", "好 的！")]
        result = audit(rows, {"val": [{"prompt": "其他"}]})
        self.assertEqual(result["review_indices"], [])
        self.assertIn("same_response", result["rows"][-1]["reasons"])
        self.assertEqual(len(result["rows"]), len(rows))

    def test_rejected_overlap_and_joined_input_are_protected(self):
        holdout = {"test": [{"instruction": "原题", "input": "补充", "output": "今晚，留步。"}]}
        result = audit([pair("换问法"), pair("原题\n补充", "AA", "BB")], holdout)
        self.assertEqual(result["reason_counts"], {"protected_response": 1, "protected_prompt": 1})
        self.assertEqual(result["review_indices"], [])

    def test_duplicate_or_conflicting_votes_are_quarantined(self):
        rows = [pair("问"), pair("问！"), pair("新"), pair("新", "今晚留步", "一起散步")]
        result = audit(rows, {"test": [{"prompt": "其他"}]})
        self.assertEqual(result["reason_counts"], {"duplicate": 2, "conflict": 2})
        self.assertEqual(result["review_indices"], [])

    def test_length_matching_preserves_only_balanced_strata(self):
        rows = [pair("甲", "一", "六七八九"), pair("乙", "1234", "12345"),
                pair("丙", "12345", "1234"), pair("丁", "6789", "56789"),
                pair("戊", "56789", "6789", strategy="contrastive_manual"),
                pair("己", "AB", "CD")]
        result = audit(rows, {"test": [{"prompt": "其他"}]})
        self.assertEqual(result["review_indices"], [2, 3, 6])
        self.assertEqual(result["reason_counts"], {"length_ratio": 1, "length_unbalanced": 2})
        self.assertEqual(result["length_counts"], {"shorter": 3, "longer": 2, "tie": 1})

    def test_invalid_or_empty_holdout_cannot_pass(self):
        for bad in [{}, {"test": []}, {"test": [None]}, {"test": [{"prompt": " \t"}]}]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                audit([pair("A")], bad)

    def test_review_contains_references_only(self):
        rows = [pair("private-string", "abcdef", "qwerty")]
        report = audit(rows, {"test": [{"prompt": "hello"}]})
        self.assertEqual(report["review_indices"], [1])
        self.assertFalse(report["approved_for_training"])
        for snippet in ["private-string", "abcdef", "qwerty"]:
            self.assertNotIn(snippet, json.dumps(report))

    def test_old_artifacts_and_reproducible_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "result.json"
            main(["--output", str(out)])
            original = out.read_bytes()
            report = json.loads(original)
            self.assertEqual(report["length_counts"], {"shorter": 132, "longer": 1, "tie": 2})
            self.assertEqual(report["identical_exact"], 2)
            self.assertEqual(report["split_stats"]["test"]["exact_chosen_qa"], 8)
            self.assertEqual(report["split_stats"]["val"]["exact_chosen_qa"], 9)
            self.assertEqual(report["split_stats"]["eval"]["exact_train_prompts"], 5)
            main(["--output", str(out)])
            self.assertEqual(original, out.read_bytes())

    def test_rejects_lfs_and_cannot_overwrite_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            test = Path(tmp) / "holdout.json"
            test.write_text("version https://git-lfs.github.com/spec/v1\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "LFS"):
                main(["--holdout", str(test), "--output", str(test.with_suffix(".out"))])
            test.write_text('[{"prompt":"a"}]', encoding="utf-8")
            with self.assertRaises(ValueError):
                main(["--holdout", str(test), "--output", str(test)])
            self.assertEqual(json.loads(test.read_bytes()), [{"prompt": "a"}])


if __name__ == "__main__":
    unittest.main()
