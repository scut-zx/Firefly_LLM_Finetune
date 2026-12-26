"""SFT entrypoint must validate data even without any ML packages."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from scripts import audit_splits, train_firefly_lora as sft


class SftDataTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def rows(self, rows, name="train.json"):
        path = self.root / name
        path.write_text(json.dumps(rows), encoding="utf8")
        return path

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, "-S", "-B", "-X", "utf8", sft.__file__, *args],
            cwd=self.root, capture_output=True, encoding="utf8", timeout=20,
        )

    def test_input_in_final_prompt(self):
        path = self.rows([dict(instruction="上文", input="条件", output="答")])
        train, val = sft.preflight(path)
        self.assertIsNone(val)
        self.assertEqual(train[0]["messages"][1], {"role": "user", "content": "上文\n条件"})

    def test_malformed_rows(self):
        q = dict(value="q", **{"from": "human"})
        a = dict(value="a", **{"from": "gpt"})
        for turns in ([], [q], [q, q], [a, q], [q, dict(a, value=" ")], [q, None]):
            with self.subTest(turns=turns), self.assertRaisesRegex(ValueError, "row 1"):
                sft.preflight(self.rows([dict(conversations=turns)]))
        for row in (dict(instruction="", output="a"), dict(instruction="q", output=" "),
                    dict(instruction="q", output="a", input=1), {}):
            with self.subTest(row=row), self.assertRaisesRegex(ValueError, "row 1"):
                sft.preflight(self.rows([row]))

    def test_second_turn_overlap_before_any_training_import(self):
        path = self.rows([dict(conversations=[
            {"from": "human", "value": "first"}, {"from": "gpt", "value": "A"},
            {"from": "human", "value": "ＦOO？"}, {"from": "gpt", "value": "B"},
        ])])
        val = self.rows([dict(instruction="foo", output="C")], "val.json")
        result = self.cli("--data", path, "--eval_data", val)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("train/eval overlap: 1", result.stderr)

    def test_missing_eval_and_pointer(self):
        path = self.rows([dict(instruction="X", output="Y")])
        result = self.cli("--data", path, "--eval_data", "not-here.json", "--dry_run")
        self.assertEqual(result.returncode, 2)
        self.assertIn("--eval_data file missing", result.stderr)
        path.write_text("version https://git-lfs.github.com/spec/v1\n", encoding="utf8")
        result = self.cli("--data", path, "--dry_run")
        self.assertEqual(result.returncode, 2)
        self.assertIn("Git LFS pointer", result.stderr)

    def test_real_grouped_v2_cli_without_site_packages(self):
        _, files = audit_splits.audit("v2", 42, False)
        train = self.rows(files["firefly_train.json"])
        val = self.rows(files["firefly_val.json"], "val.json")
        result = self.cli("--train_data", train, "--eval_data", val, "--dry_run")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("train=513 eval=34", result.stdout)
        self.assertIn("messages_sha256", result.stdout)
