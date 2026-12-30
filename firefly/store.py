"""Revisioned per-browser snapshots. Inference never holds a database transaction."""
import hashlib
import json
import re
import secrets
import sqlite3
import time
from collections import deque
from contextlib import closing, contextmanager
from datetime import date
from pathlib import Path
from threading import Condition, Event, Lock
from weakref import WeakValueDictionary

from .journal import apply, initial, public
from .studio import active_id


class Conflict(ValueError):
    pass


LEASE_SECONDS = 60
WAIT_SECONDS = 18
RECEIPT_WINDOW = 256


class _WriterQueue:
    """FIFO admission for short writer transactions on one local database.

    SQLite still owns cross-process serialization and revision checks. Never
    hold admission across a read-only poll, rendering or a model request.
    """

    def __init__(self):
        self.changed = Condition()
        self.pending = deque()

    @contextmanager
    def slot(self):
        token = object()
        with self.changed:
            self.pending.append(token)
        try:
            with self.changed:
                self.changed.wait_for(lambda: self.pending[0] is token)
            yield
        finally:
            with self.changed:
                self.pending.remove(token)
                self.changed.notify_all()


_writers = WeakValueDictionary()
_writers_lock = Lock()


def _writers_for(path):
    key = path.resolve()
    with _writers_lock:
        queue = _writers.get(key)
        if queue is None:
            queue = _WriterQueue()
            _writers[key] = queue
        return queue


def _fingerprints(owner, event):
    key = event["request_id"]
    if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", key):
        raise ValueError("请求标识须为 1 至 128 位字母、数字、点、下划线、冒号或连字符")
    # Hash the entire request, including the random ID and source revision. No
    # message, title, nickname or client-provided identifier goes in the ledger.
    try:
        body = json.dumps([owner, event], sort_keys=True, allow_nan=False,
                          separators=(",", ":")).encode()
    except (TypeError, ValueError, RecursionError):
        raise ValueError("请求无法转换为 JSON") from None
    return hashlib.sha256(key.encode()).digest(), hashlib.sha256(body).digest()


class Store:
    def __init__(self, path, clock=date.today):
        self.path, self.clock = Path(path), clock
        self._gate, self._flights = Lock(), {}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._writer = _writers_for(self.path)
        with self._writer.slot(), closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS journals(
                owner TEXT PRIMARY KEY, revision INTEGER NOT NULL, body TEXT NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS transitions(
                owner TEXT, revision INTEGER, session INTEGER, day TEXT,
                action TEXT, version INTEGER, result TEXT, PRIMARY KEY(owner, revision))""")
            db.execute("""CREATE TABLE IF NOT EXISTS requests(
                owner TEXT NOT NULL, key BLOB NOT NULL, digest BLOB NOT NULL,
                ticket BLOB, expires REAL, committed INTEGER,
                PRIMARY KEY(owner, key))""")
            # Older snapshots and receipts belong to the original companion.
            for table in ("transitions", "requests"):
                if "profile" not in {r[1] for r in db.execute(f"PRAGMA table_info({table})")}:
                    db.execute(f"ALTER TABLE {table} ADD COLUMN profile TEXT NOT NULL DEFAULT 'default'")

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

    def _claim(self, owner, key, digest, revision, deadline=None):
        """Return a fencing token, or None for a previously committed event."""
        end = deadline if deadline is not None else time.monotonic() + WAIT_SECONDS
        pause = 0.01
        with closing(self.connect()) as db:
            while True:
                # Most contenders only read. Never hold a transaction while waiting.
                row = db.execute("SELECT digest,committed,expires FROM requests "
                                 "WHERE owner=? AND key=?", (owner, key)).fetchone()
                if row:
                    if row[0] != digest:
                        raise Conflict("同一请求标识不能用于不同的操作或版本")
                    if row[1] is not None:
                        return None
                    if time.monotonic() >= end:
                        raise sqlite3.OperationalError("request in progress")
                    if row[2] > time.time():
                        time.sleep(pause)
                        pause = min(0.1, pause * 2)
                        continue
                with self._writer.slot(), db:
                    db.execute("BEGIN IMMEDIATE")
                    now = time.time()
                    # Recheck after acquiring the writer lock. A winner may have
                    # committed or renewed its claim after our initial SELECT.
                    claimed = db.execute("SELECT 1 FROM requests WHERE owner=? AND key=? "
                                         "AND (committed IS NOT NULL OR expires>?)",
                                         (owner, key, now)).fetchone()
                    if claimed:
                        continue
                    head = db.execute("SELECT revision FROM journals WHERE owner=?", (owner,)).fetchone()
                    if (head[0] if head else 0) != revision:
                        raise Conflict("另一页已更新，请刷新后重试")
                    ticket = secrets.token_bytes(16)
                    db.execute("DELETE FROM requests WHERE owner=? AND expires<=?", (owner, now))
                    db.execute("INSERT INTO requests(owner,key,digest,ticket,expires) VALUES(?,?,?,?,?)",
                               (owner, key, digest, ticket, now + LEASE_SECONDS))
                    return ticket

    def write(self, owner, event):
        if not isinstance(event, dict) or type(event.get("revision")) is not int:
            raise ValueError("请求需提供当前版本")
        if "request_id" not in event:
            return self._write(owner, event)
        key, digest = _fingerprints(owner, event)
        slot, ready = (owner, key, digest), Event()
        deadline = time.monotonic() + WAIT_SECONDS
        with self._gate:
            leader = self._flights.setdefault(slot, ready)
        try:
            # Short local bursts avoid SQLite write contention. The bounded wait
            # cannot prevent lease takeover. Always check the durable record.
            if leader is not ready:
                leader.wait(min(0.5, WAIT_SECONDS))
            return self._keyed_write(owner, event, key, digest, deadline)
        finally:
            if leader is ready:
                with self._gate:
                    self._flights.pop(slot)
                    ready.set()

    def _keyed_write(self, owner, event, key, digest, deadline):
        ticket = self._claim(owner, key, digest, event["revision"], deadline)
        if ticket is None:
            # Never replay an old transcript or superseded state into the UI.
            return self.read(owner)
        try:
            return self._write(owner, event, key, ticket)
        except Exception:
            # A failed transaction leaves no receipt. Never evict a new holder.
            with self._writer.slot(), closing(self.connect()) as db, db:
                db.execute("DELETE FROM requests WHERE owner=? AND key=? AND ticket=?",
                           (owner, key, ticket))
            raise

    def _write(self, owner, event, key=None, ticket=None):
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
        # Serialize large snapshots before queuing for the single writer.
        encoded = json.dumps(state, ensure_ascii=False)
        with self._writer.slot(), closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT revision FROM journals WHERE owner=?", (owner,)).fetchone()
            if (row[0] if row else 0) != revision:
                raise Conflict("期间发生了其他操作，本次写入未生效")
            if ticket is not None:
                fenced = db.execute("UPDATE requests SET committed=?,ticket=NULL,expires=NULL,profile=? "
                                    "WHERE owner=? AND key=? AND ticket=?",
                                    (state["revision"], active_id(state), owner, key, ticket))
                if fenced.rowcount != 1:
                    raise Conflict("请求已被接管，本次写入未生效")
            db.execute("INSERT OR REPLACE INTO journals VALUES (?,?,?)",
                       (owner, state["revision"], encoded))
            # Stale requests cannot follow the user across profile switches.
            cutoff = state["revision"] - RECEIPT_WINDOW
            db.execute("DELETE FROM requests WHERE owner=? AND (committed IS NULL OR committed<=?)",
                       (owner, cutoff))
            if kind in ("erase", "persona_delete"):
                target = event["id"] if kind == "persona_delete" else active_id(state)
                db.execute("DELETE FROM transitions WHERE owner=? AND profile=?", (owner, target))
                db.execute("DELETE FROM requests WHERE owner=? AND profile=? AND committed<=?",
                           (owner, target, revision))
            else:
                db.execute("INSERT INTO transitions VALUES (?,?,?,?,?,?,?,?)",
                           (owner, state["revision"], state["session"], str(today), kind,
                            state["version"], json.dumps(summary, ensure_ascii=False), active_id(state)))
        return public(state, today)
