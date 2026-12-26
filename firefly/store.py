"""Revisioned per-browser snapshots. Inference never holds a database transaction."""
import json
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path

from .journal import apply, initial, public


class Conflict(ValueError):
    pass


class Store:
    def __init__(self, path, clock=date.today):
        self.path, self.clock = Path(path), clock
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS journals(
                owner TEXT PRIMARY KEY, revision INTEGER NOT NULL, body TEXT NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS transitions(
                owner TEXT, revision INTEGER, session INTEGER, day TEXT,
                action TEXT, version INTEGER, result TEXT, PRIMARY KEY(owner, revision))""")

    def connect(self):
        db = sqlite3.connect(str(self.path), timeout=5)
        db.execute("PRAGMA secure_delete = ON")
        return db

    def snapshot(self, owner):
        with closing(self.connect()) as db:
            row = db.execute("SELECT body FROM journals WHERE owner=?", (owner,)).fetchone()
        return json.loads(row[0]) if row else initial()

    def read(self, owner):
        return public(self.snapshot(owner), self.clock())

    def write(self, owner, event):
        if not isinstance(event, dict) or type(event.get("revision")) is not int:
            raise ValueError("请求需提供当前版本")
        state = self.snapshot(owner)
        today = self.clock()
        revision = event["revision"]
        if state["revision"] != revision:
            raise Conflict("另一页已更新，请刷新后重试")
        apply(state, event, today)
        kind = event["kind"]
        summary = {}
        if kind == "chat":
            tr = state["messages"][-1].get("trace", {})
            summary = {k: tr[k] for k in ("scene", "style", "mode", "follow") if k in tr}
        if kind in ("adopt", "rollback", "set_style"):
            summary = dict(policy=state["policy"])
            if kind in ("adopt", "set_style"):
                summary.update(state["stack"][-1])
        if kind in ("create", "confirm"):
            summary["task"] = state["tasks"][-1]["id"]
        if kind in ("cancel", "done", "reschedule", "feedback"):
            summary["target"] = event["id"]
        if kind == "feedback":
            summary["style"] = event["style"]
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT revision FROM journals WHERE owner=?", (owner,)).fetchone()
            if (row[0] if row else 0) != revision:
                raise Conflict("期间发生了其他操作，本次写入未生效")
            db.execute("INSERT OR REPLACE INTO journals VALUES (?,?,?)",
                       (owner, state["revision"], json.dumps(state, ensure_ascii=False)))
            if kind == "erase":
                db.execute("DELETE FROM transitions WHERE owner=?", (owner,))
            else:
                db.execute("INSERT INTO transitions VALUES (?,?,?,?,?,?,?)",
                           (owner, state["revision"], state["session"], str(today), kind,
                            state["version"], json.dumps(summary, ensure_ascii=False)))
        return public(state, today)
