"""Single-flight and revision fencing, using isolated SQLite files and a fake renderer."""
import multiprocessing
import os
import sqlite3
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from firefly import store, voice
from firefly.store import Conflict, Store


CHAT = dict(request_id="example.retry-01", revision=0, kind="chat", text="今天面试没过，有点难过")


def response():
    return dict(text="我在听。", mode="offline", sources=[], warnings=[])


def writer(path, count, start, arrived, finish, results):
    """A process with its own Store instance and connection pool."""
    def slow_reply(*args, **kwargs):
        with count.get_lock():
            count.value += 1
        arrived.set()
        if not finish.wait(10):
            raise TimeoutError("test renderer stalled")
        return response()

    with patch.object(voice, "respond", slow_reply):
        instance = Store(path)
        start.wait(15)
        results.put(instance.write("alice", CHAT)["revision"])


class ReceiptTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "local.sqlite3"
        self.store = Store(self.path)
        env = patch.dict(os.environ, FIREFLY_BASE_URL="")
        env.start()
        self.addCleanup(env.stop)

    def rows(self, sql):
        db = sqlite3.connect(self.path)
        try:
            return db.execute(sql).fetchall()
        finally:
            db.close()

    def test_restart_and_replay_return_current_public_state(self):
        with patch.object(voice, "respond", return_value=response()) as model:
            first = self.store.write("alice", CHAT)
            self.assertEqual(first["revision"], 1)
            latest = self.store.write("alice", dict(kind="new_session", revision=1))
            other = Store(self.path)
            self.assertEqual(other.write("alice", dict(reversed(list(CHAT.items())))), latest)
            self.assertEqual(model.call_count, 1)
            self.assertEqual(latest["messages"], [])
        self.assertEqual([(1,), (2,)], self.rows("SELECT revision FROM transitions ORDER BY revision"))
        # Check both message text and raw client key are absent from the ledger.
        [(key, digest, committed)] = self.rows("SELECT key,digest,committed FROM requests")
        self.assertEqual((len(key), len(digest), committed), (32, 32, 1))
        for raw in (CHAT["text"], CHAT["request_id"]):
            self.assertNotIn(raw.encode(), key + digest)

    def test_owner_isolation_rebinding_and_legacy(self):
        self.store.write("alice", CHAT)
        for replacement in (dict(text="重用了键"), dict(revision=1), dict(kind="new_session")):
            with self.assertRaises(Conflict):
                self.store.write("alice", dict(CHAT, **replacement))
        self.store.write("bob", dict(CHAT, text="新手账"))
        self.assertEqual(self.store.read("bob")["messages"][0]["content"], "新手账")
        event = dict(kind="nickname", name="星", revision=1)
        self.store.write("alice", event)
        with self.assertRaises(Conflict):
            self.store.write("alice", event)

    def test_bad_keys_and_invalid_json_values_do_not_claim(self):
        for bad in ("", " ", "\n", 0, None, False, {}, [], "x" * 129, "有空格 的名字"):
            with self.assertRaises(ValueError):
                self.store.write("alice", dict(CHAT, request_id=bad))
        with self.assertRaises(ValueError):
            self.store.write("alice", dict(CHAT, extra=float("nan")))
        self.assertFalse(self.rows("SELECT * FROM requests"))

    def test_failed_validation_and_model_release_their_claim(self):
        with self.assertRaises(ValueError):
            self.store.write("alice", dict(CHAT, text=""))
        with patch.object(voice, "respond", side_effect=RuntimeError("fake failure")):
            with self.assertRaises(RuntimeError):
                self.store.write("alice", CHAT)
        self.assertFalse(self.rows("SELECT * FROM requests"))
        self.assertEqual(self.store.write("alice", CHAT)["revision"], 1)

    def test_commit_failure_rolls_back_receipt_and_state(self):
        with sqlite3.connect(self.path) as db:
            db.execute("""CREATE TRIGGER reject_transition BEFORE INSERT ON transitions
                       BEGIN SELECT RAISE(ABORT,'test failure'); END""")
        db.close()
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.write("alice", CHAT)
        self.assertEqual(self.store.read("alice")["revision"], 0)
        self.assertFalse(self.rows("SELECT * FROM requests"))
        with sqlite3.connect(self.path) as db:
            db.execute("DROP TRIGGER reject_transition")
        db.close()
        self.assertEqual(self.store.write("alice", CHAT)["revision"], 1)

    def test_busy_request_recovery_and_expired_ticket_is_fenced(self):
        key, digest = store._fingerprints("alice", CHAT)
        # Simulate the first process stopping between reservation and commit.
        original = self.store._claim("alice", key, digest, 0)
        revived = Store(self.path)
        with patch.object(store, "WAIT_SECONDS", 0):
            with self.assertRaises(sqlite3.OperationalError):
                revived.write("alice", CHAT)
        with patch.object(store.time, "time", return_value=store.time.time() + store.LEASE_SECONDS + 1):
            replacement = revived._claim("alice", key, digest, 0)
        self.assertNotEqual(original, replacement)
        with self.assertRaises(Conflict):
            self.store._write("alice", CHAT, key, original)
        self.assertEqual(revived._write("alice", CHAT, key, replacement)["revision"], 1)
        self.assertEqual([(1,)], self.rows("SELECT committed FROM requests"))

    def test_interleaved_owner_and_erase_while_model_is_busy(self):
        arrived, release = threading.Event(), threading.Event()

        def slow(*args, **kwargs):
            arrived.set()
            if not release.wait(10):
                raise TimeoutError("test renderer stalled")
            return response()

        with patch.object(voice, "respond", slow), ThreadPoolExecutor(max_workers=1) as pool:
            moving = pool.submit(self.store.write, "alice", CHAT)
            self.assertTrue(arrived.wait(5))
            try:
                with self.assertRaises(Conflict):
                    self.store.write("alice", dict(CHAT, text="不能劫持旧键"))
                self.store.write("bob", dict(kind="new_session", revision=0))
                self.store.write("alice", dict(kind="erase", revision=0, confirm=True))
            finally:
                release.set()
            with self.assertRaises(Conflict):
                moving.result(timeout=5)
        self.assertEqual(self.store.read("alice")["messages"], [])
        self.assertFalse(self.rows("SELECT * FROM requests"))
        with self.assertRaises(Conflict):
            self.store.write("alice", CHAT)

    def test_erase_replay_cannot_erase_new_content(self):
        self.store.write("alice", CHAT)
        erase = dict(kind="erase", confirm=True, revision=1, request_id="clear")
        self.store.write("alice", erase)
        self.assertEqual([(2,)], self.rows("SELECT committed FROM requests"))
        later = self.store.write("alice", dict(kind="nickname", name="星", revision=2))
        self.assertEqual(self.store.write("alice", erase), later)
        with self.assertRaises(Conflict):
            self.store.write("alice", CHAT)
        self.assertEqual(self.store.read("alice")["nickname"], "星")

    def test_window_is_bounded_and_old_revisions_never_reapply(self):
        with patch.object(store, "RECEIPT_WINDOW", 3):
            self.store.write("alice", CHAT)
            for i in range(1, 5):
                self.store.write("alice", dict(kind="new_session", revision=i, request_id=str(i)))
            self.assertEqual([(3,), (4,), (5,)], self.rows("SELECT committed FROM requests ORDER BY committed"))
            with self.assertRaises(Conflict):
                self.store.write("alice", CHAT)

    def test_threaded_retries_invoke_renderer_once(self):
        barrier = threading.Barrier(12)

        def submit(_):
            barrier.wait(timeout=5)
            return self.store.write("alice", CHAT)

        with patch.object(voice, "respond", return_value=response()) as render:
            with ThreadPoolExecutor(max_workers=12) as pool:
                results = list(pool.map(submit, range(12)))
            self.assertEqual(1, render.call_count)
            self.assertTrue(all(r == results[0] for r in results))
            self.assertEqual([(1,)], self.rows("SELECT revision FROM transitions"))

    def test_local_waiter_wakes_on_error_and_rechecks_sqlite(self):
        arrived, waiting = threading.Event(), threading.Event()

        class Signal(threading.Event):
            def wait(self, timeout=None):
                waiting.set()
                return super().wait(timeout)

        def fail_then_recover(*args, **kwargs):
            if not arrived.is_set():
                arrived.set()
                self.assertTrue(waiting.wait(5))
                raise RuntimeError("leader failed")
            return response()

        with patch.object(store, "Event", Signal), patch.object(voice, "respond", fail_then_recover):
            with ThreadPoolExecutor(max_workers=2) as pool:
                first = pool.submit(self.store.write, "alice", CHAT)
                self.assertTrue(arrived.wait(5))
                retry = pool.submit(self.store.write, "alice", CHAT)
                with self.assertRaises(RuntimeError):
                    first.result(timeout=5)
                self.assertEqual(retry.result(timeout=5)["revision"], 1)
        self.assertFalse(self.store._flights)
        self.assertEqual([(1,)], self.rows("SELECT committed FROM requests"))

    def test_stalled_local_signal_cannot_block_replay_or_lease_takeover(self):
        key, digest = store._fingerprints("alice", CHAT)
        stalled = threading.Event()
        self.store._flights["alice", key, digest] = stalled
        with patch.object(store, "LEASE_SECONDS", -1):
            self.store._claim("alice", key, digest, 0)
        with patch.object(stalled, "wait", return_value=False) as wait, \
                patch.object(voice, "respond", return_value=response()) as model:
            self.store.write("alice", CHAT)
            wait.assert_called_once_with(0.5)
            self.assertEqual(self.store.write("alice", CHAT)["revision"], 1)
            self.assertEqual(model.call_count, 1)

    def test_processes_share_the_claim(self):
        ctx = multiprocessing.get_context("spawn")
        count, start = ctx.Value("i", 0), ctx.Barrier(4)
        arrived, finish, results = ctx.Event(), ctx.Event(), ctx.Queue()
        args = (self.path, count, start, arrived, finish, results)
        workers = [ctx.Process(target=writer, args=args) for _ in range(4)]
        try:
            for proc in workers:
                proc.start()
            self.assertTrue(arrived.wait(20))
            # Release the renderer only after peers had a chance to contend.
            with patch.object(store, "WAIT_SECONDS", 0.2):
                with self.assertRaises(sqlite3.OperationalError):
                    self.store.write("alice", CHAT)
            finish.set()
            self.assertEqual([results.get(timeout=15) for _ in workers], [1] * 4)
            self.assertEqual(count.value, 1)
        finally:
            finish.set()
            for proc in workers:
                if proc.pid:
                    proc.join(15)
            results.close()
        self.assertTrue(all(proc.exitcode == 0 for proc in workers))
        self.assertEqual([(1,)], self.rows("SELECT revision FROM transitions"))
