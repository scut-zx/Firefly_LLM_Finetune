"""Exercise the legacy bridge with a temporary database and synthetic in-process generators."""
import json
import logging
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from backend import chat_store as store, logging_config as log


class IsolatedStorage(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "nested" / "chat.db"
        self.replace(store, "DB_PATH", self.path)

    def replace(self, obj, attr, *args, **kwargs):
        change = patch.object(obj, attr, *args, **kwargs)
        self.addCleanup(change.stop)
        return change.start()


class LegacyStoreTests(IsolatedStorage):
    def test_turn_rolls_back_both_rows_and_title(self):
        sid = store.ChatStore.create_session()["id"]
        with self.assertRaises(sqlite3.IntegrityError):
            store.ChatStore.save_turn(sid, "private prompt", None)
        self.assertEqual(store.ChatStore.get_messages(sid), [])
        self.assertEqual(store.ChatStore.get_session(sid)["title"], "新对话")

    def test_latest_turn_order_custom_title_and_deleted_session(self):
        sid = store.ChatStore.create_session("archived")["id"]
        store.ChatStore.save_turn(sid, "q1", "a1")
        store.ChatStore.save_turn(sid, "q2", "a2")
        self.assertEqual(store.ChatStore.list_sessions()[0]["title"], "archived")
        self.assertEqual([m["content"] for m in store.ChatStore.get_messages(sid, 2)], ["q2", "a2"])
        store.ChatStore.delete_session(sid)
        with self.assertRaises(LookupError):
            store.ChatStore.save_turn(sid, "late", "response")

    def test_changed_ratings_keep_history_but_count_once(self):
        sid = store.ChatStore.create_session()["id"]
        mid = store.ChatStore.save_turn(sid, "hello", "welcome")
        for rating in ("like", "like", "dislike", "like"):
            store.ChatStore.record_feedback(mid, rating)
        stats = store.ChatStore.get_feedback_stats()
        self.assertEqual(stats, {"likes": 1, "dislikes": 0, "total_rated": 1, "satisfaction_rate": 1.0})
        with closing(store.get_connection()) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM feedback").fetchone()[0], 3)
            store.ChatStore.delete_session(sid)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM feedback").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM messages").fetchone()[0], 0)

    def test_log_excludes_raw_content_exception_and_context(self):
        logger = logging.getLogger("firefly")
        with self.assertLogs(logger, level="INFO") as captured:
            log.log_chat_request("c1", "secret question", "secret answer", False, 89, 15)
            log.log_error("c2", RuntimeError("secret token"), {"mode": "direct", "key": "secret"})
        for record in captured.records:
            self.assertNotIn("secret", repr(vars(record)))
        chat, error = [json.loads(log.JsonFormatter().format(r)) for r in captured.records]
        self.assertEqual(chat["request_id"], "c1")
        self.assertEqual(chat["extra"]["validation_score"], 89)
        self.assertEqual(error["extra"], {"mode": "direct", "error_type": "RuntimeError"})


requires_backend = ("fastapi", "httpx", "uvicorn", "slowapi", "sse_starlette", "pydantic")


@unittest.skipUnless(all(find_spec(name) for name in requires_backend), "legacy API dependencies unavailable")
class LegacyApiTests(IsolatedStorage):
    def setUp(self):
        super().setUp()
        from backend import app
        from fastapi.testclient import TestClient
        self.app = app
        self.replace(app, "firefly_model", object())
        self.replace(app, "INFERENCE_MODE", "direct")
        self.generate = self.replace(app, "generate_direct", return_value="我会陪着你，一步一步来。")
        self.client = TestClient(app.app)
        self.addCleanup(self.client.close)
        self.messages = [
            {"role": "system", "content": "只倾听"},
            {"role": "user", "content": "第一轮"},
            {"role": "assistant", "content": "我在"},
            {"role": "user", "content": "只保留这一条"},
        ]

    def completion(self, **options):
        return self.client.post("/v1/chat/completions", json={"messages": self.messages, **options})

    def new_session(self):
        return self.client.post("/v1/sessions").json()["id"]

    def test_stateless_generations_do_not_touch_database(self):
        first = self.completion().json()
        second = self.completion(enable_validation=False).json()
        self.assertNotEqual(first["id"], second["id"])
        self.assertIsNone(first["message_id"])
        self.assertIsInstance(first["validation_score"], int)
        self.assertIsNone(second["validation_score"])
        self.assertFalse(self.path.exists())
        prompt = self.generate.call_args.args[0]
        self.assertEqual(sum(m["role"] == "system" for m in prompt), 1)
        self.assertIn("只倾听", prompt[0]["content"])

    def test_optional_session_returns_actual_assistant_id(self):
        sid = self.new_session()
        result = self.completion(session_id=sid).json()
        messages = self.client.get(f"/v1/sessions/{sid}/messages").json()["messages"]
        self.assertEqual([m["role"] for m in messages], ["user", "assistant"])
        self.assertEqual(messages[0]["content"], self.messages[-1]["content"])
        self.assertEqual(result["message_id"], messages[1]["id"])
        for mid in (messages[0]["id"], 9999):
            response = self.client.post("/v1/feedback", json={"message_id": mid, "rating": "like"})
            self.assertEqual(response.status_code, 404)
        for rating in ("like", "like", "dislike"):
            response = self.client.post("/v1/feedback", json={"message_id": result["message_id"], "rating": rating})
            self.assertEqual(response.status_code, 200)
        stats = self.client.get("/v1/feedback/stats").json()
        self.assertEqual(stats["dislikes"], 1)
        self.assertEqual(stats["likes"], 0)

    def test_invalid_requests_rejected_before_generation(self):
        self.assertEqual(self.completion(session_id="unknown").status_code, 404)
        self.assertEqual(self.completion(messages=[]).status_code, 400)
        self.assertEqual(self.completion(messages=self.messages[:-1]).status_code, 400)
        self.generate.assert_not_called()

    def test_failure_and_deleted_session_leave_no_partial_history(self):
        sid = self.new_session()
        self.generate.side_effect = RuntimeError("secret text")
        response = self.completion(session_id=sid)
        self.assertEqual(response.status_code, 500)
        self.assertNotIn("secret", response.text)
        self.assertEqual(store.ChatStore.get_messages(sid), [])
        self.generate.side_effect = lambda *a, **k: store.ChatStore.delete_session(sid) or "late"
        self.assertEqual(self.completion(session_id=sid).status_code, 404)

    def test_validator_crash_is_reported_without_payload(self):
        self.replace(self.app.FireflyResponseValidator, "validate", side_effect=RuntimeError("secret"))
        with self.assertLogs("firefly", "WARNING") as logs:
            data = self.completion().json()
        self.assertIsNone(data["validation_score"])
        self.assertIn("role_check_unavailable", str(logs.output))
        self.assertNotIn("secret", str(logs.output))

    def test_stream_persists_only_complete_answer(self):
        sid = self.new_session()
        self.replace(self.app, "_stream_direct", return_value=iter(["我在，", "你慢慢说。"]))
        response = self.completion(session_id=sid, stream=True)
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
        stored = store.ChatStore.get_messages(sid)
        self.assertEqual(events[-1]["message_id"], stored[-1]["id"])
        self.assertEqual(stored[-1]["content"], "我在，你慢慢说。")
        self.assertEqual(len(stored), 2)

    def test_broken_stream_not_recorded(self):
        def broken(*args):
            yield "prefix"
            raise RuntimeError("secret")

        sid = self.new_session()
        self.replace(self.app, "_stream_direct", broken)
        response = self.completion(session_id=sid, stream=True)
        self.assertIn("error", response.text)
        self.assertNotIn("secret", response.text)
        self.assertEqual(store.ChatStore.get_messages(sid), [])

    def test_generation_edges(self):
        self.assertEqual(self.app._sampling(0, 0.9, 50), {"do_sample": False})
        chunks = ["a<th", "ink>first</th", "ink>b<think>unterminated"]
        self.assertEqual("".join(self.app._visible_chunks(chunks)), "ab")

    def test_merged_checkpoint_not_treated_as_adapter(self):
        with patch.dict(os.environ, {
            "FIREFLY_MODEL_PATH": "base", "FIREFLY_LORA_PATH": str(self.path.parent),
            "FIREFLY_DPO_MERGED_PATH": "",
        }):
            with self.assertRaises(FileNotFoundError):
                self.app._model_paths()
            self.path.parent.mkdir()
            (self.path.parent / "config.json").touch()
            self.assertEqual(self.app._model_paths(), (str(self.path.parent), None))
            (self.path.parent / "adapter_config.json").touch()
            self.assertEqual(self.app._model_paths(), ("base", str(self.path.parent)))

    def test_companion_contract_over_in_process_http(self):
        from firefly import voice

        def local_transport(base_url, payload):
            body = json.loads(payload)
            self.assertNotIn("session_id", body)
            self.assertFalse(body["stream"])
            response = self.client.post("/v1/chat/completions", json=body)
            self.assertEqual(response.status_code, 200)
            return response.json()["choices"][0]["message"]["content"]

        with patch.dict(os.environ, {"FIREFLY_BASE_URL": "http://127.0.0.1:7860/v1",
                                     "FIREFLY_MODEL": "firefly-assistant"}):
            with patch.object(voice, "_complete", local_transport):
                result = voice.respond("今天有点累", nickname="小影", task="做一道题", style="listen")
        self.assertEqual(result["mode"], "model")
        self.assertEqual(result["text"], self.generate.return_value)
        self.assertFalse(self.path.exists())


if __name__ == "__main__":
    unittest.main()
