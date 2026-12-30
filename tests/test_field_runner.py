"""Negative controls for the scorer and branch isolation over real HTTP."""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from evaluation import field


class FieldProtocol(unittest.TestCase):
    def test_anchors_and_independent_sequences(self):
        sealed = json.loads(field.MANIFEST.read_bytes())
        self.assertEqual(sealed["baseline"], field.BASE)
        self.assertEqual(sealed["diagnosis"], field.USERS[:16])
        self.assertEqual(sealed["heldout"], field.USERS[16:])
        paths = set()
        for actor in field.USERS:
            doc = field.read(actor)
            raw = json.loads((field.CASES / (actor + ".json")).read_bytes())
            self.assertEqual(field.digest(raw), sealed["original_users"][actor])
            self.assertEqual(field.digest(doc), sealed["users"][actor])
            self.assertEqual(doc["cases"], raw["cases"])
            for stage, _, _, _, branch, _ in doc["cases"]:
                prefix = sum(doc["journey"][:stage], [])
                paths.add(field.digest([doc["start"], prefix + branch]))
        self.assertEqual(len(paths), 500)

    def test_reject_empty_negative_tests_and_duplicate_keys(self):
        with self.assertRaises(ValueError):
            field.unique([("x", True), ("x", False)])
        self.assertFalse(field.match(None, {"lacks": ["secret"]}))
        self.assertFalse(field.match(True, 1))
        self.assertFalse(field.match({"v": "red"}, {"has": ["green"]}))
        self.assertTrue(field.match("abc", {"has": ["a"], "lacks": ["z"], "len": 3}))
        doc = field.read("u01")
        doc["cases"][0][-1] = {"reply": {"any": []}}
        with self.assertRaises(ValueError):
            field.validate(doc)

    def test_checkpoints_restore_date_owner_request_cache_and_tasks(self):
        doc = dict(user="demo", start="2028-02-28",
                   journey=[[dict(kind="create", title="check", due="$tomorrow")]], cases=[
                       [1, "task", "P1", "write", [dict(kind="done", id="$task0"), dict(days=1),
                         dict(owner="other"), dict(kind="nickname", name="name")],
                        {"nickname": "name", "tasks": {"len": 0}, "today": "2028-02-29"}],
                       [1, "retry", "P1", "retry", [dict(restart=True), dict(retry=True)],
                        {"revision": 1, "tasks.0.status": "open", "today": "2028-02-28"}],
                       [0, "input", "P1", "expected error", [dict(kind="confirm")],
                        {"error": "invalid", "revision": 0}],
                       [1, "input", "P1", "negative control", [dict(read=True)], {"revision": 0}],
                       [1, "task", "P1", "missing task", [dict(kind="cancel", id="$task1")], {"revision": 1}]
                   ])
        for http in (True, False):
            rows = field.run_user(doc, http)["cases"]
            self.assertEqual([r["outcome"] for r in rows[:3]], [{}, {}, {}])
            self.assertEqual(rows[3]["outcome"]["mismatch"]["revision"], {"actual": 1, "expected": 0})
            self.assertEqual(rows[4]["outcome"]["error"], "missing_prerequisite")

    def test_rejected_mutation_is_fatal_even_when_rejection_expected(self):
        with TemporaryDirectory() as tmp:
            actor = field.Runner({"start": "2028-02-29"}, Path(tmp), None)
            unexpected = deepcopy(actor.state)
            unexpected["nickname"] = "changed"
            with patch.object(actor, "readback", return_value=unexpected):
                failure = actor.play([dict(kind="confirm")], {"error": "invalid"})
            self.assertEqual(failure["error"], "rejected_but_mutated")
