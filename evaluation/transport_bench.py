"""Compare the two journal request paths using real HTTP and ephemeral SQLite."""
import argparse
import http.client
import json
import math
import os
import platform
import sqlite3
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, Event, Lock, Thread
from unittest.mock import patch

from firefly.__main__ import server
from firefly import voice

REPORT = Path(__file__).resolve().parents[1] / "reports" / "transport.json"
SCENARIOS = ("burst", "lost_reply", "different_owners")
PATHS = ("revision_only", "with_request_id")
FANOUT = 8
DELAY_MS = 40
TIMEOUT = 30


class Renderer:
    """Count actual render invocations. The reply tags expose owner mix-ups."""

    def __init__(self):
        self.calls = 0
        self.lock = Lock()
        self.started = Event()

    def __call__(self, text, *, style, **kwargs):
        with self.lock:
            self.calls += 1
        self.started.set()
        time.sleep(DELAY_MS / 1000)
        return dict(text=style + "/" + text, mode="offline", sources=[], warnings=[])


def exchange(port, cookie=None, event=None, disconnect=None):
    """Time connect through final byte. A dropped response is not a 2xx sample."""
    start = time.perf_counter_ns()
    with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=TIMEOUT)) as client:
        headers = {"Cookie": cookie} if cookie else {}
        if event is None:
            client.request("GET", "/api/state", headers=headers)
        else:
            headers["Content-Type"] = "application/json"
            client.request("POST", "/api/event", json.dumps(event).encode(), headers)
        if disconnect is not None:
            if not disconnect.wait(TIMEOUT):
                raise RuntimeError("Renderer never observed the original event")
            return  # Close the TCP connection without reading any response.
        response = client.getresponse()
        raw = response.read()
        elapsed = (time.perf_counter_ns() - start) / 1e6
        cookie = response.getheader("Set-Cookie", "").split(";", 1)[0]
        return response.status, json.loads(raw), cookie, elapsed


def profile(port):
    status, state, cookie, _ = exchange(port)
    if status != 200 or not cookie or state["revision"] != 0:
        raise RuntimeError("Expected a fresh owner")
    return cookie


def percentile_ms(samples):
    if not samples:
        return None
    ordered = sorted(samples)
    return {"n": len(ordered), **{
        "p%d" % p: round(ordered[math.ceil(len(ordered) * p / 100) - 1], 3)
        for p in (50, 95)
    }}


def ledger(db):
    with closing(sqlite3.connect(db)) as conn:
        return conn.execute("SELECT count(*) FROM transitions WHERE action='chat'").fetchone()[0]


def trial(port, db, pool, scenario, path, serial):
    owners = FANOUT if scenario == "different_owners" else 1
    cookies = [profile(port) for _ in range(owners)]
    events = []
    for i in range(owners):
        event = dict(kind="chat", text=f"面试失败了，我很难过。样本{i}", revision=0)
        if path == "with_request_id":
            # A single key is shared even across the different owners in this trial.
            event["request_id"] = f"firefly-bench-{serial}"
        events.append(event)

    before = ledger(db)
    renderer = Renderer()
    dropped = scenario == "lost_reply"
    attempts = 1 if dropped else FANOUT
    gate = Barrier(attempts, timeout=TIMEOUT)

    def send(index):
        gate.wait()
        return exchange(port, cookies[index], events[index])

    with patch.object(voice, "respond", renderer):
        if dropped:
            exchange(port, cookies[0], events[0], disconnect=renderer.started)
            # Ensure the unseen first response committed, then retry the original
            # body unchanged. Polling is an observer, not the client's retry policy.
            deadline = time.monotonic() + TIMEOUT
            while exchange(port, cookies[0])[1]["revision"] == 0:
                if time.monotonic() >= deadline:
                    raise RuntimeError("Lost-response request never committed")
                time.sleep(0.005)
        results = list(pool.map(send, [i % owners for i in range(attempts)]))

    states = [exchange(port, cookie)[1] for cookie in cookies]
    traces = []
    for state, event in zip(states, events):
        messages = state["messages"]
        if (state["revision"] != 1 or len(messages) != 2 or state["tasks"]
                or messages[0]["content"] != event["text"]
                or messages[1]["content"] != "ask/" + event["text"]):
            raise AssertionError("Unexpected user-visible state or mixed owners")
        tr = messages[1]["trace"]
        traces.append((tr["scene"], tr["style"], tr["follow"]))
    commits = ledger(db) - before
    if commits != owners or set(traces) != {("stress", "ask", False)}:
        raise AssertionError("Unexpected committed event count or decision")
    for i, (status, body, _, _) in enumerate(results):
        if status == 200 and body["messages"] != states[i % owners]["messages"]:
            raise AssertionError("An acknowledged reply differs from the committed turn")
    return dict(owners=owners, commits=commits, render_calls=renderer.calls,
                disconnected=int(dropped), decision="stress/ask/no_follow",
                post=[dict(status=s, ms=round(ms, 3)) for s, _, _, ms in results])


def summarize(rows):
    attempts = [sample for row in rows for sample in row["post"]]
    commits = sum(r["commits"] for r in rows)
    calls = sum(r["render_calls"] for r in rows)
    return dict(rounds=len(rows), commits=commits, render_calls=calls,
                calls_per_commit=round(calls / commits, 3),
                disconnected=sum(r["disconnected"] for r in rows),
                statuses=dict(Counter(str(r["status"]) for r in attempts)),
                decision_checks=sum(r["owners"] for r in rows),
                post_ms=percentile_ms([r["ms"] for r in attempts]),
                success_ms=percentile_ms([r["ms"] for r in attempts if r["status"] == 200]))


def run(rounds=12):
    if rounds < 1:
        raise ValueError("rounds must be positive")
    rows = {s: {path: [] for path in PATHS} for s in SCENARIOS}
    with TemporaryDirectory() as tmp, patch.dict(os.environ, FIREFLY_BASE_URL=""):
        db = Path(tmp) / "journal.sqlite3"
        with server(0, db) as httpd, ThreadPoolExecutor(max_workers=FANOUT) as pool:
            worker = Thread(target=httpd.serve_forever, args=(0.05,), daemon=True)
            worker.start()
            try:
                for r in range(rounds):
                    for i, scenario in enumerate(SCENARIOS):
                        for path in (PATHS if r % 2 == 0 else PATHS[::-1]):
                            result = trial(httpd.server_port, db, pool, scenario, path,
                                           r * len(SCENARIOS) + i)
                            rows[scenario][path].append(result)
            finally:
                httpd.shutdown()
                worker.join()
    return dict(
        scope="Loopback HTTP, synthetic turns, fixed-delay renderer, temporary SQLite",
        environment=dict(os=platform.system(), python=platform.python_version(),
                         sqlite=sqlite3.sqlite_version, backlog=httpd.request_queue_size),
        config=dict(rounds=rounds, fanout=FANOUT, delay_ms=DELAY_MS,
                    order="alternate paths each round", percentile="nearest rank"),
        summary={s: {p: summarize(v) for p, v in group.items()} for s, group in rows.items()},
        trials=rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=12)
    parser.add_argument("--output", type=Path, default=REPORT)
    args = parser.parse_args()
    result = run(args.rounds)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    print(json.dumps(result["summary"], indent=2))
