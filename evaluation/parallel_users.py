"""Replay independent browser journeys on one loopback server and temporary store."""
import argparse
import hashlib
import json
import os
import platform
import re
import sqlite3
import time
import traceback
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, Lock, Thread
from unittest.mock import patch

from evaluation.transport_bench import TIMEOUT, exchange, percentile_ms
from firefly import persona_chat
from firefly.__main__ import server
from firefly.store import Store

REPORT = Path(__file__).resolve().parents[1] / "reports" / "parallel_users.json"
NAME = "澄海"
MARKER = re.compile(r"JRN[0-9]{3}[ABC]")
PROMPT = "准备面试有点紧张，练习编号 "


def markers(body):
    return set(MARKER.findall(json.dumps(body, ensure_ascii=False)))


def same_state(left, right):
    # The UI's date can change at midnight even on a read.
    return dict(left, today=None) == dict(right, today=None)


class Visitor:
    def __init__(self, index, port):
        self.index, self.port = index, port
        self.a, self.b, self.c = (f"JRN{index:03d}{slot}" for slot in "ABC")
        self.cookie = None
        self.state = None
        self.samples = []
        self.history = []
        self.memo = {}

    def check(self, ok, reason):
        if not ok:
            raise AssertionError(f"user {self.index}, after {len(self.history)} writes: {reason}")

    def request(self, label, event=None, expected=200):
        start = time.perf_counter_ns()
        status, body, cookie, ms = exchange(self.port, self.cookie, event)
        self.samples.append((label, status, round(ms, 3), start, time.perf_counter_ns()))
        self.check(status == expected, f"{label} expected HTTP {expected}, received {status}")
        if event is None:
            self.check(cookie and self.cookie in (None, cookie), "missing or changed cookie")
            self.cookie = cookie
        self.check(markers(body) <= {self.a, self.b, self.c}, f"foreign marker in {label}")
        return body

    def write(self, kind, twins=None, **fields):
        revision = len(self.history)
        # Each user deliberately reuses every other user's request ID at this revision.
        event = dict(kind=kind, revision=revision, request_id=f"shared-{revision}", **fields)
        if twins is None:
            state = self.request("write", event)
        else:
            retry = twins.submit(self.request, "pair", event)
            state = self.request("pair", event)
            self.check(same_state(retry.result(), state), "concurrent replies differ")
        self.check(state["revision"] == revision + 1, "missing or duplicate write")
        profile = state["studio"]["active"]
        if kind == "erase":
            self.memo.pop(profile, None)
        if kind == "chat" and event["text"].startswith("记住："):
            self.memo[profile] = event["text"][3:]
        self.check(markers(state) <= {self.memo.get(profile)}, "other profile's marker")
        self.state = state
        self.history.append((revision + 1, profile, kind))
        return event

    def replay(self, event):
        self.check(same_state(self.request("replay", event), self.state), "stale replay state")

    def current(self, profile, marker=None):
        studio = self.state["studio"]
        self.check(studio["active"] == profile and studio["card"]["name"] == NAME, "wrong role")
        self.check(studio["has_memo"] == bool(marker), "unexpected memo flag")
        self.check(markers(self.state) == ({marker} if marker else set()), "wrong visible marker")
        if not marker:
            self.check(not self.state["messages"], "expected empty history")

    def adopt(self, variant):
        self.write("persona_preview", name=NAME, original=True, variant=variant)
        self.write("persona_adopt")
        profile = self.state["studio"]["active"]
        self.check(profile != "default" and self.state["studio"]["card"]["variant"] == variant,
                   "wrong variant")
        self.current(profile)
        return profile

    def recall(self, profile, marker):
        self.write("chat", text="我的备忘是什么？")
        self.current(profile, marker)
        reply = self.state["messages"][-1]
        self.check(reply["role"] == "assistant" and marker in reply["content"], "wrong recall")

    def visit(self, start, twins):
        start.wait(timeout=TIMEOUT)  # Only clients synchronize, once before the first GET.
        first = self.request("open")
        self.check(first["revision"] == 0 and not markers(first) and not first["model"], "bad start")
        a = self.adopt(0)
        save_a = self.write("chat", text="记住：" + self.a)
        paired = self.write("chat", text=PROMPT + self.a, twins=twins)
        self.recall(a, self.a)

        b = self.adopt(1)
        self.check(a != b, "same-name roles merged")
        self.replay(paired)
        save_b = self.write("chat", text="记住：" + self.b)
        self.recall(b, self.b)
        self.write("persona_switch", id=a)
        self.current(a, self.a)
        self.replay(save_b)
        self.recall(a, self.a)

        # Half of the owners retain the very profile the others erase.
        if self.index % 2:
            self.write("persona_switch", id=b)
            self.current(b, self.b)
            victim, stale, survivor, keep = b, save_b, a, self.a
        else:
            victim, stale, survivor, keep = a, save_a, b, self.b
        erase = self.write("erase", confirm=True)
        self.current(victim)
        self.request("erased_retry", stale, 409)
        fresh = self.write("chat", text="记住：" + self.c)
        self.replay(erase)
        self.recall(victim, self.c)
        self.write("persona_switch", id=survivor)
        self.current(survivor, keep)
        self.replay(fresh)
        self.recall(survivor, keep)
        self.request("changed_body", dict(fresh, text="记住：不能覆盖"), 409)
        self.check(same_state(self.request("reload"), self.state), "reload mismatch")
        self.victim, self.survivor, self.keep = victim, survivor, keep

    def verify(self, db):
        """Verify persisted state and every remaining ledger row after all clients finish."""
        token = self.cookie.split("=", 1)[1]
        owner = hashlib.sha256(token.encode()).hexdigest()
        row = db.execute("SELECT revision, body FROM journals WHERE owner=?", (owner,)).fetchone()
        self.check(row and row[0] == len(self.history), "missing or wrong journal revision")
        state = json.loads(row[1])
        book = state["_studio"]
        self.check(book["active"] == self.survivor and state["memo"] == self.keep
                   and book["saved"][self.victim]["memo"] == self.c
                   and markers(state) == {self.keep, self.c}, "incorrect persisted markers")
        # Erase removes older receipts and transitions for the active profile only.
        erased_at = next(r for r, p, action in self.history if action == "erase")
        kept = [(r, p, k) for r, p, k in self.history if p != self.victim or r >= erased_at]
        transitions = db.execute("SELECT revision,profile,action FROM transitions "
                                 "WHERE owner=? ORDER BY revision", (owner,)).fetchall()
        receipts = db.execute("SELECT committed,profile FROM requests "
                              "WHERE owner=? ORDER BY committed", (owner,)).fetchall()
        self.check(transitions == [item for item in kept if item[2] != "erase"], "wrong transitions")
        self.check(receipts == [(r, p) for r, p, k in kept], "wrong receipts")
        return dict(user=self.index, erased_variant=self.index % 2, revision=row[0],
                    transitions=len(transitions), receipts=len(receipts))


def summarize(visitors):
    samples = [sample for user in visitors for sample in user.samples]
    by_kind = {}
    for name in sorted({s[0] for s in samples}):
        group = [s for s in samples if s[0] == name]
        by_kind[name] = dict(statuses=dict(Counter(str(s[1]) for s in group)),
                             ms=percentile_ms([s[2] for s in group]))
    # Measure overlapping client calls without delaying or synchronizing the renderer.
    overlap = 0
    for user in visitors:
        pair = [s for s in user.samples if s[0] == "pair"]
        if len(pair) == 2:
            overlap += max(s[3] for s in pair) < min(s[4] for s in pair)
    return dict(requests=len(samples), writes=sum(len(v.history) for v in visitors),
                statuses=dict(Counter(str(s[1]) for s in samples)), overlapping_pairs=overlap,
                post_ms=percentile_ms([s[2] for s in samples if s[0] not in ("open", "reload")]),
                by_kind=by_kind)


def run(users=20):
    if not 2 <= users <= 20:
        raise ValueError("users must be between 2 and 20")
    calls, lock = Counter(), Lock()
    respond = persona_chat.respond
    write = Store.write
    errors, failures = [], []

    def observed(store, owner, event):
        start = time.perf_counter()
        try:
            return write(store, owner, event)
        except sqlite3.Error as exc:
            where = traceback.extract_tb(exc.__traceback__)[-1]
            errors.append(dict(kind=event["kind"], revision=event["revision"],
                               ms=round((time.perf_counter() - start) * 1000, 3),
                               error=type(exc).__name__, message=str(exc),
                               function=where.name, line=where.lineno))
            raise

    def counted(text, **kwargs):
        with lock:
            calls[text, kwargs["memory"]] += 1
        return respond(text, **kwargs)

    with TemporaryDirectory() as folder, patch.dict(os.environ, FIREFLY_BASE_URL="",
                                                    FIREFLY_MODEL="", FIREFLY_API_KEY=""):
        db = Path(folder) / "parallel.sqlite3"
        with server(0, db) as httpd, patch.object(persona_chat, "respond", counted), \
                patch.object(Store, "write", observed):
            clients = [Visitor(i, httpd.server_port) for i in range(users)]
            start = Barrier(users)
            worker = Thread(target=httpd.serve_forever, args=(0.05,), daemon=True)
            worker.start()
            try:
                with ThreadPoolExecutor(users) as twins, ThreadPoolExecutor(users) as pool:
                    jobs = [pool.submit(v.visit, start, twins) for v in clients]
                    completed = []
                    for v, job in zip(clients, jobs):
                        try:
                            job.result()
                            completed.append(v)
                        except AssertionError as exc:
                            failures.append(str(exc))
            finally:
                httpd.shutdown()
                worker.join()
        if calls != Counter((PROMPT + v.a, v.a) for v in clients):
            failures.append("unexpected render count or wrong local memory at render time")
        with closing(sqlite3.connect(db)) as conn:
            if (len({v.cookie for v in clients}) != users
                    or conn.execute("SELECT COUNT(*) FROM journals").fetchone()[0] != users):
                failures.append("owner count mismatch")
            checks = []
            for v in completed:
                try:
                    checks.append(v.verify(conn))
                except AssertionError as exc:
                    failures.append(str(exc))
    return dict(scope="One loopback server, offline role replies, temporary SQLite",
                passed=not errors and not failures, sqlite_errors=errors, failures=failures,
                environment=dict(os=platform.system(), python=platform.python_version(),
                                 sqlite=sqlite3.sqlite_version, backlog=httpd.request_queue_size),
                config=dict(users=users, name=NAME, variants=[0, 1], percentile="nearest rank"),
                summary=dict(summarize(clients), render_calls=sum(calls.values()),
                             verified_journals=len(checks)), final=checks)


def batch(users=20, rounds=4):
    """Use an independent temporary database and server for each round."""
    if rounds < 1:
        raise ValueError("rounds must be positive")
    source = Path(__file__).resolve().parents[1] / "firefly" / "store.py"
    return dict(store_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                observed_runs=[run(users) for _ in range(rounds)])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--users", type=int, default=20)
    parser.add_argument("--rounds", type=int, default=1)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = batch(args.users, args.rounds)
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    for i, result in enumerate(report["observed_runs"], 1):
        print(json.dumps(dict(round=i, summary=result["summary"], failures=result["failures"],
                              sqlite_errors=result["sqlite_errors"]), indent=2))
    if not all(r["passed"] for r in report["observed_runs"]):
        raise SystemExit(1)
