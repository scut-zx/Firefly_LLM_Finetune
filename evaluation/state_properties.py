"""Seeded, offline model checks against real Store.write transactions."""
import argparse
import json
import os
import random
import sqlite3
import subprocess
import sys
import tempfile
from collections import Counter
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from firefly import voice
from firefly.store import Conflict, Store


ROOT = Path(__file__).resolve().parents[1]
BASE = "e9a5893c1c21e210fde22b2349899213cfb3a780"
START = date(2028, 2, 27)
SEEDS = (13, 29, 47, 83, 109, 137, 173, 211)
STEPS = 640


class MemoryStore(Store):
    """Only the connection target changes. Keep SQLite alive between transactions."""

    def connect(self):
        db = sqlite3.connect(self.uri, uri=True)
        db.execute("PRAGMA secure_delete = ON")
        return db


@contextmanager
def isolated(disk=False):
    with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, FIREFLY_BASE_URL=""), \
            patch.object(voice, "_complete", side_effect=AssertionError("unexpected model call")):
        clock = [START]
        path = Path(tmp) / "fixture.db"
        if disk:
            yield Store(path, lambda: clock[0]), clock
        else:
            class Local(MemoryStore):
                uri = "file:state-" + uuid4().hex + "?mode=memory&cache=shared"
            with closing(sqlite3.connect(Local.uri, uri=True)):
                yield Local(path, lambda: clock[0]), clock


def equal(name, expected, actual):
    if expected != actual:
        raise AssertionError(f"{name}: expected {str(expected)[:180]}, got {str(actual)[:180]}")


@dataclass
class Profile:
    # Abstract state. No calls to the production parser, planner or permission logic.
    nickname: str = ""
    memo: str = ""
    session: int = 1
    default: bool = True
    local: bool = False
    dates: set = field(default_factory=set)
    visits: list = field(default_factory=list)
    tasks: dict = field(default_factory=dict)
    closed_dates: dict = field(default_factory=dict)
    pending: dict = None
    plan: dict = None

    def quiet(self, today):
        return self.default or self.local or str(today) in self.dates

    def planning(self, event):
        action = event["kind"][5:]
        p = self.plan
        if not p or p["status"] in ("cancelled", "done"):
            if action != "draft":
                return False
            self.plan = dict(title=event["title"], status="draft", version=0,
                             count=0, proposal=4, evidence=[])
        elif p["proposal"]:
            if action == "discard" and not p["version"]:
                self.plan = None
            elif action == "discard":
                p["proposal"] = 0
            elif action == "accept":
                p.update(version=p["version"] + 1, count=len(p["evidence"]) + p["proposal"],
                         proposal=0, status="paused" if p["status"] == "paused" else "active")
            else:
                return False
        elif action == "revise":
            # Generated requests specify an exact number of remaining steps.
            p["proposal"] = min(int(event["instruction"][2]), 12 - len(p["evidence"]))
        elif action == "step" and p["status"] == "active":
            p["evidence"].append(event["evidence"])
            if len(p["evidence"]) == p["count"]:
                p["status"] = "done"
        else:
            transitions = {("active", "pause"): "paused", ("paused", "resume"): "active",
                           ("active", "cancel"): "cancelled", ("paused", "cancel"): "cancelled"}
            if (p["status"], action) not in transitions:
                return False
            p["status"] = transitions[p["status"], action]
        return True

    def move(self, e, day):
        k, rev, today = e["kind"], e["revision"] + 1, str(day)
        if k.startswith("plan_"):
            return self.planning(e)
        if k == "nickname":
            self.nickname = e["name"]
        elif k == "new_session":
            self.session += 1
            self.pending, self.local = None, False
        elif k == "quiet":
            self.default = e["enabled"]
        elif k == "unmute_session":
            if not self.local:
                return False
            self.local = False
        elif k in ("mute_date", "unmute_date"):
            if e["day"] < today or (e["day"] in self.dates) != (k == "unmute_date"):
                return False
            if k == "mute_date" and len(self.dates) >= 31:
                return False
            self.dates.symmetric_difference_update([e["day"]])
        elif k == "chat":
            text = e["text"]
            if text.startswith("约好明天"):
                if self.pending:
                    return False
                self.pending = dict(title=text[4:], due=str(day + timedelta(days=1)), reward="")
            elif text.startswith("记住："):
                self.memo = text[3:]
            elif text == "别催我":
                self.local = True
            elif text in ("今天别催我", "明天别催我", "今天和明天别催我"):
                union = self.dates | {str(day + timedelta(days=i)) for i, word
                                      in enumerate(("今天", "明天")) if word in text}
                if len(union) > 31:
                    return False
                self.dates = union
            elif text == "我回来啦":
                ready = [(t["due"], key) for key, t in self.tasks.items()
                         if t["status"] == "open" and t["due"] <= today]
                if (ready and not self.pending and not self.quiet(day) and
                        all(s != self.session and d != day for s, d, _ in self.visits)):
                    self.visits.append((self.session, day, min(ready)[1]))
            else:
                raise AssertionError(f"unmodeled chat {text}")
        elif k == "discard":
            if not self.pending:
                return False
            self.pending = None
        elif k in ("create", "confirm"):
            spec = self.pending if k == "confirm" else e
            if not spec or spec["due"] < today:
                return False
            self.tasks[rev] = dict(title=spec["title"], due=spec["due"], reward=spec.get("reward", ""),
                                   status="open", id=rev)
            if k == "confirm":
                self.pending = None
        elif k in ("done", "cancel", "reschedule"):
            task = self.tasks.get(e["id"])
            if not task or task["status"] != "open" or e.get("due", today) < today:
                return False
            if k == "reschedule":
                task["due"] = e["due"]
            else:
                task.update(status={"done": "done", "cancel": "cancelled"}[k], closed=rev)
                self.closed_dates[rev] = today
        else:
            raise AssertionError(f"unmodeled action {k}")
        return True

    def check(self, raw, view, day):
        for name in ("session", "nickname", "pending"):
            equal(name, getattr(self, name), view[name])
        equal("tasks by id", self.tasks, {t["id"]: {k: v for k, v in t.items() if k != "closed_on"}
                                         for t in view["tasks"]})
        equal("task count", len(self.tasks), len(view["tasks"]))
        for t in view["tasks"]:
            if "closed_on" in t:  # Older snapshots only had the commit number.
                equal("closure day", self.closed_dates[t["closed"]], t["closed_on"])
        equal("memo", self.memo, raw.get("memo", ""))
        equal("memo flag", bool(self.memo), view["studio"]["has_memo"])
        equal("default mute", self.default, view.get("quiet_default", raw["quiet"]))
        equal("session mute", self.local, view.get("quiet_session", raw["muted_session"]))
        equal("single dates", sorted(self.dates), view["quiet_dates"])
        equal("effective mute", self.quiet(day), view["quiet"])
        mission = view["mission"]
        if mission:
            steps, draft = mission["steps"], mission["draft"]
            evidence = [s["evidence"] for s in steps if s["evidence"]]
            equal("completed prefix", evidence + [""] * (len(steps) - len(evidence)),
                  [s["evidence"] for s in steps])
            if draft:
                equal("offline draft", ("offline", 0), (draft["mode"], draft["calls"]))
            mission = dict(title=mission["title"], status=mission["status"], version=mission["version"],
                           evidence=evidence, count=len(steps), proposal=len(draft["texts"]) if draft else 0)
        equal("plan", self.plan, mission)


class Replay:
    """One browser, multiple independent profiles. Every event goes through SQLite."""

    def __init__(self, store, clock, owner="left"):
        self.store, self.clock, self.owner = store, clock, owner
        self.active = "default"
        self.profiles = {"default": Profile()}
        self.accepted, self.receipts, self.audit = [], {}, {}
        self.counts, self.commits, self.cues = Counter(), Counter(), Counter()
        self.last = None
        self.before = store.snapshot(owner)
        self.blank = self.before

    @property
    def profile(self):
        return self.profiles[self.active]

    def day(self, offset=0):
        return str(self.clock[0] + timedelta(days=offset))

    def expect(self, event):
        kind, rev = event["kind"], len(self.accepted) + 1
        target = None
        if kind == "persona_adopt":
            self.active = "p" + str(rev)
            self.profiles[self.active] = Profile()
        elif kind == "persona_switch":
            if event["id"] not in self.profiles:
                return False
            self.active = event["id"]
        elif kind == "persona_delete":
            target = event["id"]
            if target == "default" or target not in self.profiles or not event["confirm"]:
                return False
            del self.profiles[target]
            if target == self.active:
                self.active = "default"
        elif kind == "erase":
            if not event["confirm"]:
                return False
            target = self.active
            self.profiles[target] = Profile()
        elif kind != "persona_preview" and not self.profile.move(event, self.clock[0]):
            return False
        if target:
            self.audit = {n: p for n, p in self.audit.items() if p != target}
            self.receipts = {n: p for n, p in self.receipts.items() if p != target}
        else:
            self.audit[rev] = self.active
        self.receipts.pop(rev - 256, None)
        self.receipts[rev] = self.active
        self.accepted.append(event)
        return True

    def ledger(self):
        with closing(self.store.connect()) as db:
            for table, key, expected in (("requests", "committed", self.receipts),
                                         ("transitions", "revision", self.audit)):
                rows = db.execute(f"SELECT {key},profile FROM {table} WHERE owner=? ORDER BY {key}",
                                  (self.owner,)).fetchall()
                equal(table, sorted(expected.items()), rows)

    def send(self, kind, **fields):
        n = len(self.accepted)
        previous_active = self.active
        previous_visits = len(self.profile.visits)
        self.profile.dates = {d for d in self.profile.dates if d >= self.day()}
        if kind in ("retry", "rebind", "stale"):
            idx = fields["index"] % n
            event = self.accepted[idx].copy()
            want = "replay" if kind == "retry" and idx + 1 in self.receipts else "conflict"
            if kind == "rebind":
                event["revision"] = n
            elif kind == "stale":
                event["request_id"] = "stale"
        else:
            # Reuse the key after a rejected operation. It must not have kept a receipt.
            event = dict(kind=kind, request_id=f"request-{n}", revision=n, **fields)
            want = "commit" if self.expect(event) else "invalid"
        self.last = event
        old, p = self.before, self.profile
        p.dates = {d for d in p.dates if d >= self.day()}
        try:
            view = self.store.write(self.owner, event)
            outcome = "replay" if view["revision"] == n else "commit"
        except Conflict:
            outcome = "conflict"
        except ValueError:
            outcome = "invalid"
        equal("transaction", want, outcome)
        raw = self.store.snapshot(self.owner)
        if outcome != "commit":
            equal("no write", old, raw)
            if outcome == "replay":
                equal("retry returns current view", self.store.read(self.owner), view)
            else:
                view = self.store.read(self.owner)
        else:
            self.commits[kind] += 1
            if kind == "chat" and fields["text"] == "我回来啦":
                # A repeated greeting in the same session must not re-surface a task.
                follow = len(p.visits) > previous_visits
                msg = view["messages"][-1]
                equal("return cue", follow, msg["trace"]["follow"])
                self.cues["follow" if follow else "silent"] += 1
                if follow:
                    title = p.tasks[p.visits[-1][2]]["title"]
                    equal("earliest due task", True, title in msg["content"])
                else:
                    equal("quiet greeting", False, any("「" + t["title"] + "」" in msg["content"]
                                                       for t in p.tasks.values()))
            if kind.startswith("plan_") and old.get("mission") and view["mission"]:
                before = old["mission"]["steps"]
                after = view["mission"]["steps"]
                if kind == "plan_accept":
                    done = [step for step in before if step["evidence"]]
                    equal("completed steps preserved", done, after[:len(done)])
                    equal("confirmed draft", old["mission"]["draft"]["texts"],
                          [s["text"] for s in after[len(done):]])
                elif kind == "plan_step":
                    equal("step text", [s["text"] for s in before], [s["text"] for s in after])
                elif kind != "plan_draft":
                    equal("plan not replaced", before, after)
            if kind == "erase":
                equal("empty journal", dict(self.blank, revision=n + 1, context_start=n + 1),
                      {k: v for k, v in raw.items() if k != "_studio"})
                equal("empty preview", None, view["studio"]["preview"])
            if previous_active != self.active:
                restored = old.get("_studio", {}).get("saved", {}).get(self.active, self.blank)
                equal("restored profile", dict(restored, revision=n + 1),
                      {k: v for k, v in raw.items() if k != "_studio"})
        equal("revision", len(self.accepted), view["revision"])
        equal("stored revision", len(self.accepted), raw["revision"])
        for key in ("messages", "tasks", "pending", "nickname", "mission", "session"):
            equal(f"public {key}", raw.get(key), view[key])
        equal("active", self.active, view["studio"]["active"])
        equal("roster", set(self.profiles), {row["id"] for row in view["studio"]["roster"]})
        p.check(raw, view, self.clock[0])
        saved = raw.get("_studio", {}).get("saved", {})
        equal("saved profiles", set(self.profiles) - {self.active}, set(saved))
        for key, data in saved.items():
            previous = old.get("_studio", {}).get("saved", {}).get(key)
            if previous is None:
                previous = {k: v for k, v in old.items() if k not in ("revision", "_studio")}
            equal("inactive profile immutable", previous, data)
        self.before = raw
        self.counts[outcome] += 1
        if kind in ("erase", "persona_delete") or outcome != "commit":
            self.ledger()

    def add(self, variant):
        self.send("persona_preview", name="桐木", variant=variant, original=True)
        self.send("persona_adopt")


def random_step(rng, x):
    """Sample from the reference state, including deliberately impossible moves."""
    p, n = x.profile, len(x.accepted)
    r = rng.randrange(100)
    if r < 13:
        mode = rng.choice(("retry", "retry", "stale", "rebind"))
        index = rng.choice(list(x.receipts)) - 1 if mode == "rebind" else rng.randrange(n)
        x.send(mode, index=index)
    elif r < 21:
        x.send("persona_switch", id=rng.choice(list(x.profiles) + ["missing"]))
    elif r < 24:
        x.send("erase", confirm=bool(rng.randrange(5)))
    elif r < 29:
        tag = f"{x.owner}-{n}"
        if rng.randrange(2):
            x.send("chat", text="记住：" + tag)
        else:
            x.send("nickname", name=tag)
    elif r < 34:
        x.send("new_session")
    elif r < 44:
        x.send("chat", text="我回来啦")
    elif r < 49:
        x.send("quiet", enabled=rng.choice((False, False, True)))
    elif r < 54:
        x.send(rng.choice(("mute_date", "unmute_date")), day=x.day(rng.choice((-1, 0, 0, 1, 2))))
    elif r < 60:
        if p.local and rng.randrange(2):
            x.send("unmute_session")
        else:
            x.send("chat", text=rng.choice(("别催我", "今天别催我", "明天别催我")))
    elif r < 69:
        x.send("create", title=rng.choice(("下棋", "做拼图", "校对")),
               due=x.day(rng.choice((0, 0, 1, 2))), reward=f"茶点{n}")
    elif r < 75:
        if p.pending and rng.randrange(4):
            x.send(rng.choice(("confirm", "confirm", "discard")))
        else:
            x.send("chat", text="约好明天去运动")
    elif r < 85:
        available = [i for i, t in p.tasks.items() if t["status"] == "open"]
        target = rng.choice(available if available and rng.randrange(4) else list(p.tasks) + [-1])
        kind = rng.choice(("done", "cancel", "reschedule"))
        x.send(kind, id=target, **({"due": x.day(rng.randrange(-1, 4))} if kind == "reschedule" else {}))
    else:
        plan = p.plan
        if not plan or plan["status"] in ("done", "cancelled"):
            choices = ("draft", "draft", "draft", "step")
        elif plan["proposal"]:
            choices = ("accept", "accept", "accept", "discard", "step")
        elif plan["status"] == "paused":
            choices = ("resume", "resume", "step", "revise", "cancel")
        else:
            choices = ("step", "step", "step", "step", "revise", "pause", "cancel", "accept")
        action = rng.choice(choices)
        data = {"draft": dict(title=f"练习-{x.owner}-{n}", mode="offline"),
                "revise": dict(instruction=f"改为{rng.choice((1, 2, 3))}步", mode="offline"),
                "step": dict(evidence=f"{x.owner}-{n}")}
        x.send("plan_" + action, **data.get(action, {}))


def seeded(seed, steps=STEPS):
    rng = random.Random(seed)
    with isolated() as (db, clock):
        pair = [Replay(db, clock, name) for name in ("left", "right")]
        failed = None
        turn = 0
        try:
            for x in pair:
                x.add(1)
                x.add(2)
            for turn in range(1, steps + 1):
                if rng.randrange(12) == 0:
                    clock[0] += timedelta(days=1)
                x = rng.choice(pair)
                random_step(rng, x)
            for x in pair:
                x.ledger()
                equal("other owner", x.before, db.snapshot(x.owner))
        except AssertionError as error:
            failed = dict(turn=turn, owner=x.owner, event=x.last, reason=str(error))
        return dict(seed=seed, attempted_turns=turn, failure=failed,
                    outcomes=pair[0].counts + pair[1].counts, actions=pair[0].commits + pair[1].commits,
                    return_cues=pair[0].cues + pair[1].cues)


def boundary(x, name):
    """Small deterministic witnesses, kept outside the random stream."""
    send = x.send
    if name == "capacity":
        for n in range(3, 34):
            send("mute_date", day=x.day(n))
        send("chat", text="明天别催我")
        send("unmute_date", day=x.day(3))
        send("chat", text="今天和明天别催我")
        send("chat", text="今天别催我")
    elif name == "daily":
        send("mute_date", day=x.day())
        send("quiet", enabled=False)
        send("new_session")
        send("unmute_date", day=x.day())
    elif name == "session":
        send("chat", text="别催我")
        send("quiet", enabled=False)
        send("unmute_session")
    elif name == "same_title":
        for n in (0, 1):
            send("create", title="打球", due=x.day(n))
        send("retry", index=0)
        send("reschedule", id=1, due=x.day(3))
        send("cancel", id=2)
        send("done", id=1)
        send("cancel", id=1)
        send("reschedule", id=2, due=x.day(5))
    elif name == "plan":
        send("plan_draft", title="练习表达", mode="offline")
        send("plan_accept")
        send("plan_step", evidence="排练记录")
        send("plan_pause")
        send("plan_revise", instruction="改为2步", mode="offline")
        send("plan_step", evidence="不可写入")
        send("plan_accept")
        send("plan_step", evidence="仍暂停")
        send("plan_resume")
        send("plan_step", evidence="第二条")
        send("plan_step", evidence="第三条")
        send("plan_cancel")
    elif name == "erase":
        x.add(1)
        send("nickname", name="留在第一本")
        x.add(2)
        send("chat", text="记住：擦掉的备忘")
        send("chat", text="约好明天去运动")
        send("plan_draft", title="整理图纸")
        send("erase", confirm=True)
        send("nickname", name="新称呼")
        send("retry", index=8)
        send("retry", index=5)
        send("persona_switch", id="p2")
        send("persona_delete", id="p4", confirm=True)
        send("persona_switch", id="p4")
        send("persona_delete", id="p2", confirm=True)
    elif name == "receipt_window":
        send("nickname", name="第一个版本")
        for _ in range(255):
            send("new_session")
        send("retry", index=0)
        send("new_session")
        send("retry", index=0)
        send("retry", index=1)
    else:
        raise AssertionError(name)


def run():
    cases = {}
    for name in ("capacity", "daily", "session", "same_title", "plan", "erase", "receipt_window"):
        with isolated() as (db, clock):
            x = Replay(db, clock)
            try:
                boundary(x, name)
                x.ledger()
                cases[name] = None
            except AssertionError as error:
                cases[name] = dict(event=x.last, reason=str(error))
    runs = [seeded(s) for s in SEEDS]
    return dict(boundary_failures=cases, random_turns_per_seed=STEPS, setup_per_seed=8,
                outcomes=sum((row["outcomes"] for row in runs), Counter()),
                return_cues=sum((row.pop("return_cues") for row in runs), Counter()),
                actions=sum((row.pop("actions") for row in runs), Counter()), runs=runs)


def baseline():
    """Only local Git blobs for the pinned build. No checkout or dependency install."""
    env = dict(os.environ, GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="", FIREFLY_BASE_URL="")
    env.pop("PYTHONPATH", None)
    modules = ("__init__", "adaptation", "author", "identity", "intent", "journal", "learning",
               "mission", "persona", "persona_chat", "routing", "store", "studio", "voice")
    items = [f"firefly/{module}.py" for module in modules]
    items.extend(("firefly/scenes.json", "backend/validator.py", "data/firefly_knowledge.json"))
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        for path in items:
            target = folder / path
            target.parent.mkdir(exist_ok=True)
            target.write_bytes(subprocess.check_output(
                ["git", "cat-file", "blob", BASE + ":" + path], cwd=ROOT, env=env))
        (folder / "state_properties.py").write_bytes(Path(__file__).read_bytes())
        raw = subprocess.check_output([sys.executable, "-B", "-S", "-X", "utf8", "-c",
                                       "import json, state_properties as s; print(json.dumps(s.run()))"],
                                      cwd=folder, env=env)
    return dict(commit=BASE, **json.loads(raw))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compare", action="store_true", help="also run the pinned local Git baseline")
    parser.add_argument("--write", action="store_true", help="save the comparison in reports/")
    args = parser.parse_args()
    if args.write and not args.compare:
        parser.error("--write requires --compare to retain the historical evidence")
    current = run()
    report = dict(current=current)
    if args.compare:
        report["baseline"] = baseline()
    text = json.dumps(report, indent=2, ensure_ascii=False) + "\n"
    if args.write:
        (ROOT / "reports/state_properties.json").write_bytes(text.encode("utf-8"))
    else:
        print(text, end="")
    if any(current["boundary_failures"].values()) or any(r["failure"] for r in current["runs"]):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
