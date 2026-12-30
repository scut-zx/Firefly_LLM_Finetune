import http.client
import json
import os
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from threading import Thread
from unittest.mock import patch

from firefly.__main__ import server
from firefly.store import Store, Conflict
from firefly import voice


class JournalTest(unittest.TestCase):
    def setUp(self):
        clean = patch.dict(os.environ, FIREFLY_BASE_URL="")
        clean.start()
        self.addCleanup(clean.stop)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "local.sqlite3"
        self.day = date(2026, 12, 31)
        self.store = Store(self.path, lambda: self.day)
        self.state = self.store.read("a")

    def send(self, kind, **params):
        self.state = self.store.write("a", dict(revision=self.state["revision"], kind=kind, **params))
        return self.state

    def say(self, text):
        return self.send("chat", text=text)["messages"][-1]

    def task(self):
        self.say("约好明天练自我介绍，完成后吃蛋糕卷")
        self.assertFalse(self.state["tasks"])
        self.assertEqual(self.state["pending"]["due"], "2027-01-01")
        return self.send("confirm")["tasks"][0]["id"]

    def test_confirm_and_done_only_once(self):
        t = self.task()
        self.assertNotIn("蛋糕卷", self.say("待办都打勾了，说好吃什么？")["content"])
        self.assertEqual("open", self.state["tasks"][0]["status"])
        self.send("done", id=t)
        self.assertIn("蛋糕卷", self.state["messages"][-1]["content"])
        self.send("new_session")
        self.assertIn("蛋糕卷", self.say("待办都打勾了，说好吃什么？")["content"])
        with self.assertRaises(ValueError):
            self.send("done", id=t)

    def test_discard_or_expire_pending(self):
        self.say("约好今天试讲")
        self.day += timedelta(days=1)
        with self.assertRaises(ValueError):
            self.send("confirm")
        self.send("discard")
        self.assertFalse(self.state["tasks"])
        self.assertIsNone(self.state["pending"])

    def test_reschedule_cancellation_and_explicit_query(self):
        t = self.task()
        self.send("quiet", enabled=False)
        self.send("reschedule", id=t, due="2027-01-02")
        self.day += timedelta(days=1)
        self.assertFalse(self.say("早上好")["trace"]["follow"])
        self.assertIn("2027-01-02", self.say("我很焦虑，但我想看一下还有什么约定？")["content"])
        self.assertIn("练自我介绍", self.say("还有哪些待办？")["content"])
        self.send("cancel", id=t)
        self.day += timedelta(days=1)
        self.send("new_session")
        self.assertFalse(self.say("晚上好")["trace"]["follow"])
        self.assertNotIn("自我介绍", self.say("还有什么任务？")["content"])

    def test_quiet_opt_in_cue_limit_and_today(self):
        self.task()
        self.day += timedelta(days=1)
        self.assertFalse(self.say("我回来啦")["trace"]["follow"])
        self.send("quiet", enabled=False)
        self.say("今天别催我")
        self.assertTrue(self.state["quiet"])
        self.send("new_session")
        self.assertFalse(self.say("我回来啦")["trace"]["follow"])
        self.day += timedelta(days=1)
        self.assertFalse(self.say("面试失败了")["trace"]["follow"])
        self.assertTrue(self.say("晚上好")["trace"]["follow"])
        self.assertFalse(self.say("你好")["trace"]["follow"])
        self.send("new_session")
        self.assertFalse(self.say("早安")["trace"]["follow"])
        self.day += timedelta(days=1)
        self.assertTrue(self.say("早上好")["trace"]["follow"])

    def vote(self, style="listen"):
        message = self.say("今天面试没过，有点难过")
        self.send("feedback", id=message["id"], style=style)
        return message["id"]

    def test_evidence_adopt_override_and_rollback(self):
        mid = self.vote()
        self.send("feedback", id=mid, style="listen")
        self.vote()
        self.assertEqual(len(self.state["candidates"]), 1)
        self.assertEqual(self.state["candidates"][0]["sessions"], 1)
        with self.assertRaises(ValueError):
            self.send("adopt", scene="stress")
        self.send("new_session")
        self.vote()
        candidate = self.state["candidates"][0]
        self.assertEqual([candidate[k] for k in ("before", "after", "guards")], [0, 2, 48])
        self.assertEqual(self.state["policy"]["stress"], "ask")
        self.send("adopt", scene="stress")
        self.send("new_session")
        self.assertEqual("listen", self.say("又失败了，真沮丧")["trace"]["style"])
        m = self.say("我挺难过的，直接说第一步")
        self.assertEqual("step", m["trace"]["style"])
        with self.assertRaises(ValueError):
            self.send("feedback", id=m["id"], style="step")
        self.send("rollback")
        self.assertEqual(self.state["policy"]["stress"], "ask")
        self.assertEqual(self.state["version"], 2)
        self.assertFalse(self.state["candidates"])

    def test_disagreement_and_direct_preference(self):
        for style in ("step", "listen", "listen"):
            self.send("new_session")
            self.vote(style)
        self.assertFalse(self.state["candidates"][0]["eligible"])
        self.send("set_style", scene="stress", style="step")
        self.assertEqual("step", self.say("又失败了，真沮丧")["trace"]["style"])
        self.assertFalse(self.state["candidates"])
        self.send("rollback")
        self.assertEqual(self.state["policy"]["stress"], "ask")

    def test_private_history_only(self):
        self.task()
        self.say("还有哪些待办？")
        self.say("我喜欢散步")
        with patch.object(voice, "respond", wraps=voice.respond) as renderer:
            self.say("你觉得呢")
            history = renderer.call_args.kwargs["history"]
            self.assertEqual(len(history), 2)
            self.assertIn("散步", history[0]["content"])
            self.assertNotIn("自我介绍", str(history))
        self.assertNotIn("trace", self.say("你是机器人吗？"))
        self.send("new_session")
        with patch.object(voice, "respond", wraps=voice.respond) as renderer:
            self.say("再聊一会儿")
            self.assertEqual(renderer.call_args.kwargs["history"], [])

    def test_erase_prevents_rollback_and_stale_replay(self):
        self.task()
        self.send("nickname", name="星")
        self.send("set_style", scene="stress", style="listen")
        old = self.state["revision"]
        self.assertFalse(self.store.read("b")["tasks"])
        self.send("erase", confirm=True)
        self.assertFalse(self.state["can_rollback"])
        self.assertFalse(self.state["tasks"])
        with self.assertRaises(Conflict):
            self.store.write("a", dict(kind="nickname", name="星", revision=old))
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM transitions").fetchone()[0], 0)
            self.assertNotIn("蛋糕卷", db.execute("SELECT body FROM journals").fetchone()[0])

    def test_simultaneous_updates(self):
        def submit(i):
            try:
                self.store.write("a", dict(revision=0, kind="nickname", name=str(i)))
                return True
            except Conflict:
                return False
        with ThreadPoolExecutor(max_workers=6) as pool:
            self.assertEqual(1, sum(pool.map(submit, range(16))))

    def test_http_boundary(self):
        with server(0, self.path) as httpd:
            worker = Thread(target=httpd.serve_forever, daemon=True)
            worker.start()
            try:
                def call(url="/api/state", payload=None, **headers):
                    client = http.client.HTTPConnection("127.0.0.1", httpd.server_port, timeout=3)
                    client.request("POST" if payload else "GET", url, payload, headers)
                    resp = client.getresponse()
                    result = resp.status, resp.getheader("Set-Cookie"), resp.read()
                    client.close()
                    return result
                code, cookie, body = call()
                self.assertEqual(200, code)
                self.assertIn("HttpOnly", cookie)
                self.assertTrue(json.loads(body)["quiet"])
                data = json.dumps(dict(kind="nickname", name="开拓者", revision=0))
                headers = {"Content-Type": "application/json"}
                self.assertEqual(403, call("/api/event", data, **headers)[0])
                headers["Cookie"] = cookie.split(";")[0]
                self.assertEqual(403, call("/api/event", data, Origin="https://example.org", **headers)[0])
                self.assertEqual(200, call("/api/event", data, **headers)[0])
                self.assertEqual(409, call("/api/event", data, **headers)[0])
                self.assertFalse(json.loads(call()[2])["nickname"])
                self.assertEqual(404, call("/../data/firefly.json")[0])
                self.assertEqual(403, call(Host="example.org")[0])
                for path in ("/", "/app.js", "/style.css", "/lab"):
                    self.assertEqual(200, call(path)[0])
            finally:
                httpd.shutdown()
                worker.join()
