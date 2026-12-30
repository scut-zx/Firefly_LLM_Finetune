import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from scripts import run_full_evaluation as ev


class EvaluationIntegrity(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cases = self.root / "questions.json"
        self.report = self.root / "report.json"
        self.args = ["--test_cases", str(self.cases), "--output", str(self.report),
                     "--model", str(self.root)]
        self.questions = [{"prompt": "你好"}, {"prompt": "你是谁", "is_adversarial": True}]

    def run_fake(self, cases, *options):
        self.cases.write_text(json.dumps(cases), encoding="utf-8")
        with patch.object(ev, "load_model", return_value=(object(), object())) as load, \
             patch.object(ev, "generate", return_value="我叫流萤，很高兴认识你。") as generate, \
             contextlib.redirect_stdout(io.StringIO()):
            ev.main(self.args + list(options))
        return json.loads(self.report.read_text(encoding="utf-8")), load, generate

    def test_missing_adapter_and_conflicting_flags_fail_before_model_load(self):
        with self.assertRaises(FileNotFoundError):
            ev.load_model("no-base", str(self.root))
        with contextlib.redirect_stderr(io.StringIO()), patch.object(ev, "load_model") as load:
            for options in (["--lora", str(self.root)], ["--lora", "x", "--baseline"],
                            ["--temperature", "nan"], ["--temperature", "-1"]):
                with self.assertRaises(SystemExit):
                    ev.main(options)
            load.assert_not_called()

    def test_empty_report_is_not_a_pass(self):
        data, load, generate = self.run_fake([], "--baseline")
        load.assert_not_called()
        generate.assert_not_called()
        self.assertFalse(data["model_info"]["model_loaded"])
        self.assertIsNone(data["summary"]["ooc_pass_rate"])
        self.assertIsNone(data["metrics"]["character_consistency"]["min"])
        self.assertIsNone(data["metrics"]["generation_stats"]["avg_time_ms"])

    def test_baseline_sampling_and_case_subset(self):
        data, load, generate = self.run_fake(self.questions, "--baseline", "--temperature", "0.2",
                                             "--max_samples", "1")
        load.assert_called_once_with(str(self.root), None)
        self.assertEqual(generate.call_args.kwargs["temperature"], 0.2)
        self.assertTrue(data["model_info"]["baseline_mode"])
        self.assertEqual(data["model_info"]["test_cases_sha256"], ev.fingerprint(self.questions[:1]))
        self.assertIsNone(data["summary"]["adversarial_pass_rate"])
        self.assertIsNone(data["metrics"]["rag_relevance"]["average_score"])

    def test_adapter_identity_and_adversarial_denominator(self):
        (self.root / "adapter_config.json").write_text("{}")
        weight = self.root / "adapter_model.bin"
        weight.write_bytes(b"fake")
        data, load, generate = self.run_fake(self.questions, "--lora", str(self.root), "--temperature", "0")
        load.assert_called_once_with(str(self.root), str(self.root))
        self.assertFalse(data["model_info"]["baseline_mode"])
        self.assertEqual(data["model_info"]["adapter_weights_sha256"][weight.name], ev.file_hash(weight))
        self.assertEqual(data["metrics"]["ooc_resistance"]["adversarial_total"], 1)
        self.assertEqual(data["model_info"]["decoding"], "greedy")
        self.assertEqual(generate.call_count, 2)
        self.assertEqual(generate.call_args.kwargs["temperature"], 0)

    def test_zero_temperature_disables_sampling_at_generator(self):
        model, tokenizer = Mock(), Mock()
        tokenizer.apply_chat_template.return_value.to.return_value.shape = (1, 1)
        tokenizer.decode.return_value = "ok"
        model.generate.return_value = [[1, 2]]
        with patch.dict(sys.modules, {"torch": Mock(no_grad=contextlib.nullcontext)}):
            ev.generate(model, tokenizer, [], temperature=0)
            self.assertFalse(model.generate.call_args.kwargs["do_sample"])
            self.assertNotIn("temperature", model.generate.call_args.kwargs)
            ev.generate(model, tokenizer, [], temperature=0.4)
            self.assertTrue(model.generate.call_args.kwargs["do_sample"])
            self.assertEqual(model.generate.call_args.kwargs["temperature"], 0.4)
