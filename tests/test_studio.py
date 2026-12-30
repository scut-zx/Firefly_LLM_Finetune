import http.client
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from threading import Thread
from unittest.mock import patch

from firefly import studio, voice
from firefly.__main__ import server
from firefly.store import Store, Conflict


class StudioTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Path(folder.name) / "test.sqlite"
        self.store = Store(self.db)
        self.owner = "local-fixture"
        env = patch.dict(os.environ, FIREFLY_BASE_URL="", FIREFLY_MODEL="", FIREFLY_API_KEY="")
        env.start()
        self.addCleanup(env.stop)

    def send(self, kind, **kw):
        event = dict(kind=kind, revision=self.store.read(self.owner)["revision"], **kw)
        return self.store.write(self.owner, event)

    def create(self, name, variant=0):
        self.send("persona_preview", name=name, variant=variant)
        return self.send("persona_adopt", fields={})["studio"]["active"]

    def talk(self, text):
        return self.send("chat", text=text)["messages"][-1]["content"]

    def test_profile_switch_preserves_draft_plan_and_rejects_old_events(self):
        self.talk("记住：我的原始备忘")
        self.send("plan_draft", title="学习外语", mode="offline")
        self.talk("约好明天复习")
        old = self.store.read(self.owner)
        key = self.create("澄海")
        first = self.store.read(self.owner)
        self.assertIsNone(first["mission"])
        self.assertIsNone(first["pending"])
        self.assertNotIn("原始备忘", str(first))
        with self.assertRaises(Conflict):
            self.store.write(self.owner, {"kind":"plan_accept", "revision":old["revision"]})
        self.send("nickname", name="小张")
        self.talk("记住：小张的隐私")
        self.send("persona_switch", id="default")
        self.assertIn("原始备忘", self.talk("我让你记住了什么？"))
        self.assertEqual(self.store.read(self.owner)["mission"], old["mission"])
        self.assertEqual(self.store.read(self.owner)["pending"], old["pending"])
        self.send("persona_switch", id=key)
        self.assertEqual(Store(self.db).read(self.owner)["nickname"], "小张")
        self.send("erase", confirm=True)
        self.assertNotIn("小张的隐私", str(self.store.snapshot(self.owner)))
        self.assertEqual(self.store.read(self.owner)["studio"]["active"], key)
        self.send("persona_switch", id="default")
        self.assertIn("原始备忘", self.talk("我的备忘是什么"))

    def test_delete_and_memory_replacement(self):
        first = self.create("雨天")
        self.talk("记住：旧记录")
        self.assertIn("旧记录", self.talk("我的备忘是什么"))
        self.talk("记住：新记录")
        self.assertNotIn("旧记录", str(self.store.snapshot(self.owner)))
        self.assertIn("新记录", self.talk("我的备忘是什么"))
        self.talk("忘记这条记忆")
        self.assertNotIn("新记录", str(self.store.snapshot(self.owner)))
        self.talk("记住：要清掉的内容")
        second = self.create("雨天", 1)
        self.assertNotEqual(first, second)
        with self.assertRaises(ValueError):
            self.send("persona_delete", id=first)
        self.send("persona_delete", id=first, confirm=True)
        self.assertNotIn("要清掉的内容", str(self.store.snapshot(self.owner)))
        with closing(sqlite3.connect(self.db)) as db:
            for table in ("transitions", "requests"):
                self.assertFalse(db.execute(f"SELECT 1 FROM {table} WHERE profile=?", (first,)).fetchall())
        self.assertEqual(self.send("persona_delete", id=second, confirm=True)["studio"]["active"], "default")
        with self.assertRaises(ValueError):
            self.send("persona_delete", id="default", confirm=True)
        with self.assertRaises(ValueError):
            self.send("persona_switch", id=first)

    def test_named_plans_and_repeated_visits(self):
        self.create("小鹿")
        self.assertNotEqual(self.talk("你好"), self.talk("小鹿，我回来啦"))
        self.talk("小鹿，约好明天画画")
        self.assertEqual(self.store.read(self.owner)["pending"]["title"], "画画")
        self.send("persona_edit", fields={"habit": "我喜欢捡漂亮的落叶。"})
        self.assertIn("漂亮的落叶", self.talk("你有什么习惯？"))
        self.assertEqual(self.store.read(self.owner)["pending"]["title"], "画画")

    def test_export_over_http_does_not_include_memo(self):
        with server(0, self.db) as httpd:
            th = Thread(target=httpd.serve_forever, daemon=True)
            th.start()
            try:
                def call(path, cookie="", body=None):
                    with closing(http.client.HTTPConnection("127.0.0.1", httpd.server_port, timeout=4)) as client:
                        client.request("POST" if body else "GET", path, json.dumps(body) if body else None,
                                       {"Cookie":cookie, "Content-Type":"application/json"})
                        res = client.getresponse()
                        return res.status, res.getheader("Set-Cookie", "").split(";")[0], res.read()
                for path in ("/studio", "/portrait.js", "/studio.js", "/studio.css"):
                    self.assertEqual(call(path)[0], 200)
                _, cookie, _ = call("/api/state")
                for i, command in enumerate([dict(kind="persona_preview", name="小晴"),
                                               dict(kind="persona_adopt"),
                                               dict(kind="chat", text="记住：不能外发")]):
                    status, _, raw = call("/api/event", cookie, dict(command, revision=i))
                    self.assertEqual(status, 200)
                target = "/api/card?id=" + json.loads(raw)["studio"]["active"]
                code, _, content = call(target, cookie)
                self.assertEqual(code, 200)
                self.assertEqual(json.loads(content)["data"]["name"], "小晴")
                self.assertNotIn("不能外发", content.decode())
                self.assertEqual(call(target)[0], 403)
                self.assertEqual(call(target, call("/api/state")[1])[0], 404)
            finally:
                httpd.shutdown()
                th.join()

    def test_migrate_existing_db_safely(self):
        alt = self.db.with_name("legacy.db")
        with closing(sqlite3.connect(alt)) as db, db:
            db.execute("CREATE TABLE transitions(owner,revision,session,day,action,version,result)")
            db.execute("INSERT INTO transitions VALUES('a',1,1,'today','new_session',0,'{}')")
            db.execute("CREATE TABLE requests(owner,key,digest,ticket,expires,committed,PRIMARY KEY(owner,key))")
        Store(alt)
        Store(alt)
        with closing(sqlite3.connect(alt)) as db:
            self.assertEqual(db.execute("SELECT profile FROM transitions").fetchone(), ("default",))

    def test_optional_writer_consent_minimization_and_failure(self):
        os.environ.update(FIREFLY_BASE_URL="https://invalid.example/v1", FIREFLY_MODEL="generic")
        with patch.object(voice, "_complete") as api:
            self.talk("记住：隐私行程")
            preview = self.send("persona_preview", name="月桂")["studio"]["preview"]
            with self.assertRaises(ValueError):
                self.send("persona_expand", confirm=False)
            api.assert_not_called()
            api.return_value = '{"bad":"fake"}'
            with self.assertRaises(ValueError):
                self.send("persona_expand", confirm=True)
            self.assertEqual(self.store.read(self.owner)["studio"]["preview"], preview)
            output = dict(tagline="一位园丁", style="温和而简洁", background="我在花圃照顾新芽。",
                          habit="我常在清晨浇水。", greeting="早安，新叶长出来了。",
                          listen="你慢慢说，我会听。", ask="你想听听我的建议吗？",
                          step="先从一粒种子开始。写下简历里的一件事。")
            api.return_value = json.dumps(output)
            improved = self.send("persona_expand", confirm=True)["studio"]["preview"]
            self.assertTrue(improved["model_authored"])
            self.assertFalse(improved["sources"])
            self.assertNotIn("隐私行程", api.call_args.args[1].decode())
            self.assertEqual(self.store.read(self.owner)["studio"]["active"], "default")
            adopted = self.send("persona_adopt")["studio"]["active"]
            self.assertEqual(studio.export(self.store.snapshot(self.owner), adopted)["data"]["first_mes"],
                             output["greeting"])
            self.send("persona_preview", name="爱丽丝")
            api.reset_mock()
            with self.assertRaises(ValueError):
                self.send("persona_expand", confirm=True)
            api.assert_not_called()
