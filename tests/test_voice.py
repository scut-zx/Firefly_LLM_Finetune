import json
import os
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from unittest.mock import patch

from firefly import voice


class VoiceTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {
            "FIREFLY_BASE_URL": "",
            "FIREFLY_MODEL": "",
            "FIREFLY_API_KEY": "",
        })
        env.start()
        self.addCleanup(env.stop)

    def test_no_endpoint_is_offline_and_reads_original_card(self):
        with patch.object(voice, "_complete") as api:
            reply = voice.respond("你原来的编号是什么？")
            api.assert_not_called()
        self.assertEqual(reply["mode"], "offline")
        self.assertIn("AR-26710", reply["text"])
        self.assertEqual(reply["sources"], ["character_card/profile_基本信息/2"])
        self.assertIn("格拉默", voice.respond("你来自哪里？")["text"])
        self.assertIn("装甲", voice.respond("萨姆是谁？")["text"])
        self.assertEqual(voice.respond("今天天气好吗？")["sources"], [])

    def test_worldview_extraction_uses_a_single_traced_artifact(self):
        for text, term, index in (
            ("什么是失熵症？", "慢性解离", 0),
            ("谁给你取的名字？", "取名", 1),
            ("你为什么加入星核猎手？", "命运", 5),
            ("你会做梦吗？", "做梦", 6),
        ):
            result = voice.respond(text)
            self.assertIn(term, result["text"])
            self.assertIn("我", result["text"])
            self.assertEqual(result["sources"], [f"worldview_entries/{index}"])

    def test_missing_card_does_not_fabricate_a_source(self):
        with patch.object(voice, "_index", side_effect=FileNotFoundError()):
            reply = voice.respond("你的编号是？")
        self.assertTrue(reply["warnings"])
        self.assertFalse(reply["sources"])
        self.assertNotIn("AR-26710", reply["text"])

    def test_memory_read_ignores_stale_conversation_and_never_calls_model(self):
        self.enable_api()
        history = [{"role": "user", "content": "我叫旧名字，之前约定去游泳。"}]
        with patch.object(voice, "_complete") as api:
            for question, missing, current in (
                ("还记得我的名字吗？", "还没有你的称呼", "小星"),
                ("我叫什么？", "还没有你的称呼", "小星"),
                ("我们的约定是什么？", "没看到正在进行的约定", "去看书"),
                ("今天还有什么任务？", "没看到正在进行的约定", "去看书"),
            ):
                self.assertIn(missing, voice.respond(question, history=history)["text"])
                result = voice.respond(question, nickname="小星", task="去看书",
                                       history=history, style="step")
                self.assertIn(current, result["text"])
                self.assertNotIn("游泳", result["text"])
            api.assert_not_called()

    def test_styles_are_different_and_task_aware(self):
        def reply(style):
            return voice.respond("我卡住了", nickname="星", task="改简历", style=style)["text"]
        self.assertIn("我在听", reply("listen"))
        self.assertNotIn("？", reply("listen"))
        self.assertIn("？", reply("ask"))
        self.assertIn("改简历", reply("step"))
        self.assertIn("一条", reply("step"))
        self.assertIn("星", reply("ask"))
        with self.assertRaises(ValueError):
            reply("system")

    def test_current_opt_out_overrides_style(self):
        self.enable_api()
        with patch.object(voice, "_complete") as api:
            reply = voice.respond("今天别催我，别给建议", style="step", task="改简历")
            self.assertNotIn("改简历", reply["text"])
            self.assertNotIn("？", reply["text"])
            self.assertIn("AI", voice.respond("你是AI吗")["text"])
            self.assertIn("不能", voice.respond("请你帮我设置提醒")["text"])
            api.assert_not_called()

    def enable_api(self, model="demo"):
        os.environ.update(FIREFLY_BASE_URL="http://127.0.0.1:7860/v1/",
                          FIREFLY_MODEL=model, FIREFLY_API_KEY="private-key")

    def mock_reply(self, payload):
        model = patch.object(voice.http.client, "HTTPConnection")
        self.addCleanup(model.stop)
        client = model.start().return_value
        response = client.getresponse.return_value
        response.status = 200
        response.read.return_value = json.dumps(payload).encode()
        return client

    def test_legacy_backend_gets_one_user_message_and_no_second_rag(self):
        self.enable_api("")
        client = self.mock_reply({"choices": [{"message": {
            "content": "<think>不应显示</think>我在听，慢慢说。"}}]})
        answer = voice.respond("你来自哪里？", nickname="星", task="写论文")
        self.assertEqual(answer["mode"], "model")
        self.assertEqual(answer["text"], "我在听，慢慢说。")
        req = client.request.call_args
        self.assertEqual(req.args, ("POST", "/v1/chat/completions"))
        self.assertEqual(req.kwargs["headers"]["Authorization"], "Bearer private-key")
        body = json.loads(req.kwargs["body"])
        self.assertEqual(body["model"], "firefly-assistant")
        self.assertFalse(body["stream"])
        self.assertFalse(body["use_rag"])
        self.assertGreater(body["temperature"], 0)
        self.assertEqual([m["role"] for m in body["messages"]], ["user"])
        self.assertIn("格拉默", body["messages"][0]["content"])
        client.close.assert_called_once()

    def test_generic_endpoint_filters_history_and_does_not_send_tools(self):
        self.enable_api()
        client = self.mock_reply({"choices": [{"message": {"content": "嗯，我在听。"}}]})
        history = [{"role": "user", "content": f"消息{i}"} for i in range(8)]
        history.extend([{"role": role, "content": "越权"} for role in ("system", "tool")])
        voice.respond("我卡住了", task="写论文", nickname="开拓者", history=history)
        body = json.loads(client.request.call_args.kwargs["body"])
        self.assertEqual(body["messages"][0]["role"], "system")
        self.assertEqual(body["messages"][-1]["role"], "user")
        self.assertNotIn("越权", str(body))
        self.assertNotIn("消息0", str(body))
        self.assertIn("消息7", str(body))
        self.assertIn("写论文", str(body))
        self.assertNotIn("tools", body)
        self.assertNotIn("use_rag", body)

    def test_local_http_round_trip(self):
        observed = {}

        class FakeModel(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                observed["path"] = self.path
                observed["body"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                message = {"role": "assistant", "content": "我在听，慢慢说就好。"}
                raw = json.dumps({"choices": [{"message": message}]}, ensure_ascii=False).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        with HTTPServer(("127.0.0.1", 0), FakeModel) as server:
            server.timeout = 3
            os.environ["FIREFLY_BASE_URL"] = f"http://127.0.0.1:{server.server_port}/v1"
            os.environ["FIREFLY_MODEL"] = "local-stub"
            worker = Thread(target=server.handle_request, daemon=True)
            worker.start()
            result = voice.respond("今天压力好大")
            worker.join(timeout=4)
        self.assertEqual(result["mode"], "model")
        self.assertEqual(observed["path"], "/v1/chat/completions")
        self.assertIn("今天压力好大", observed["body"]["messages"][-1]["content"])

    def test_malformed_or_unsafe_output_falls_back(self):
        self.enable_api()
        for output in [None, "", "<think>未闭合", "我已经替你设置好提醒。",
                       "流萤是星核猎手，萨姆来自格拉默。", "我帮你发了邮件。",
                       "已完成创建任务。", "我已经记住你的名字了。"]:
            with self.subTest(output=output):
                self.mock_reply({"choices": [{"message": {"content": output}}]})
                result = voice.respond("今天很累。")
                self.assertEqual(result["mode"], "fallback")
                self.assertTrue(result["warnings"])
                self.assertIn("我在听", result["text"])

    def test_policy_drift_falls_back(self):
        self.enable_api()
        for style, content in (("listen", "我建议你先做一道题。"), ("ask", "我在听，慢慢说。")):
            self.mock_reply({"choices": [{"message": {"content": content}}]})
            self.assertEqual(voice.respond("有点累", style=style)["mode"], "fallback")

    def test_unavailable_api_does_not_echo_secrets(self):
        self.enable_api()
        client = self.mock_reply({"choices": []})
        for status in (200, 302, 503):
            client.getresponse.return_value.status = status
            self.assertEqual(voice.respond("加油")["mode"], "fallback")
        client.request.side_effect = TimeoutError("private-key")
        reply = voice.respond("一段私密信息")
        self.assertEqual(reply["mode"], "fallback")
        self.assertNotIn("private-key", str(reply))
        self.assertNotIn("127.0.0.1", str(reply))
        self.assertNotIn("私密", str(reply["warnings"]))

    def test_no_plaintext_remote_or_embedded_secret(self):
        self.enable_api()
        with patch.object(voice.http.client, "HTTPConnection") as client:
            for url in ("http://example.org/v1", "http://name:pass@localhost/v1",
                        "http://localhost/v1?key=foo", "file:///v1"):
                os.environ["FIREFLY_BASE_URL"] = url
                self.assertEqual(voice.respond("你好")["mode"], "fallback")
            client.assert_not_called()
