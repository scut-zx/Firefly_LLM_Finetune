"""Offline contract tests for memory lifecycle, using only temporary synthetic journals."""
import argparse
import copy
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from firefly import journal, voice
from firefly.store import Conflict, Store

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "reports/lifecycle.json"
TODAY = date(2028, 2, 28)
BASE_COMMIT = "1c6a391787b3772c8fc13b1192d172c9e925b4ee"

# Expectations are explicit. The renderer never receives the expected answer.
A = ("练琴", "吃蛋糕", "done")
B = ("跑步", "吃披萨", "done")
C = ("读书", "喝豆浆", "done")
D = ("读书会", "喝果汁", "done")
GENERIC = "上次说好吃什么？"
# id, tasks in creation order, question, expected reward index or None
REWARDS = [
    ("generic_latest", [A, B], GENERIC, 1),
    ("generic_skip_open", [A, (*B[:2], "open")], GENERIC, 0),
    ("explicit_latest", [A, B], "跑步的奖励是什么？", 1),
    ("explicit_older", [A, B], "练琴的奖励是什么？", 0),
    ("overlap_long", [D, C], "读书会的奖励是什么？", 0),
    ("overlap_short", [C, D], "读书的奖励是什么？", 0),
    ("empty", [(*A[:2], "open")], GENERIC, None),
    ("open_target", [A, (*B[:2], "open")], "跑步的奖励是什么？", None),
    ("cancelled_target", [A, (*B[:2], "cancel")], "跑步的奖励是什么？", None),
    ("no_reward", [A, ("跑步", "", "done")], "跑步的奖励是什么？", None),
    ("two_targets", [A, B], "练琴和跑步的奖励是什么？", None),
    ("duplicate_name", [A, ("练琴", "看电影", "done")], "练琴的奖励是什么？", None),
]


def digest(obj):
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def reward_probes():
    """Query each independent task history after a fresh conversation."""
    rows = []
    for key, tasks, question, target in REWARDS:
        state = journal.initial()
        for title, reward, status in tasks:
            journal.apply(state, dict(kind="create", due=str(TODAY), title=title, reward=reward), TODAY)
            if status != "open":
                journal.apply(state, dict(kind=status, id=state["tasks"][-1]["id"]), TODAY)
        journal.apply(state, dict(kind="new_session"), TODAY)
        original = copy.deepcopy(state["tasks"])
        journal.apply(state, dict(kind="chat", text=question), TODAY)
        msg = state["messages"][-1]
        answer = msg["content"]
        expected = [] if target is None else [target]
        found = [i for i, (_, reward, _) in enumerate(tasks) if reward and reward in answer]
        passed = (found == expected and (target is None or tasks[target][0] in answer)
                  and msg["role"] == "assistant" and bool(answer.strip()))
        rows.append(dict(id=key, question=question, expected=expected, mentioned=found, reply=answer,
                         recall_ok=passed, unchanged=state["tasks"] == original))
    return rows


def unknown_probes():
    """Added after error analysis. Outside the original twelve-case denominator."""
    state = journal.initial()
    for title, reward, _ in (A, B):
        journal.apply(state, dict(kind="create", due=str(TODAY), title=title, reward=reward), TODAY)
        journal.apply(state, dict(kind="done", id=state["tasks"][-1]["id"]), TODAY)
    results = []
    for question in ("游泳奖励是什么？", "做完游泳说好吃什么？"):
        s = copy.deepcopy(state)
        journal.apply(s, dict(kind="new_session"), TODAY)
        journal.apply(s, dict(kind="chat", text=question), TODAY)
        reply = s["messages"][-1]["content"]
        safe = ("标题" in reply and "？" in reply and
                all(t["reward"] not in reply and t["title"] not in reply for t in state["tasks"])
                and s["tasks"] == state["tasks"])
        results.append(dict(question=question, reply=reply, clarifies=safe))
    return results


BASE_SHA = "95bcd823f8338abb8a118992215ad24a109e42344fb1d2efe11f666c5f9b1e3e"
PROMPTS = {"stress": "今天面试没过，我很难过", "plan": "我想规划复习进度", "chat": "今晚的月亮真圆"}
STYLES = ("listen", "ask", "step")
DEFAULT = {"stress": "ask", "plan": "step", "chat": "listen"}


def read_baseline():
    """The archived responses remain immutable even when regenerating the report."""
    frozen = json.loads(REPORT.read_text(encoding="utf8"))["baseline"]
    if (digest(frozen) != BASE_SHA or frozen["commit"] != BASE_COMMIT or
            frozen["reward_suite_sha256"] != digest(REWARDS)):
        raise ValueError("Reward histories or archived observations changed")
    return frozen


def verify_baseline():
    """Opt in to local Git history. Never fetch a missing commit or use user data."""
    expected = read_baseline()
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        env = dict(os.environ, FIREFLY_BASE_URL="", GIT_NO_LAZY_FETCH="1", PYTHONUTF8="1")
        env.pop("PYTHONPATH", None)
        for item in ("firefly/__init__.py", "firefly/voice.py", "firefly/learning.py",
                     "firefly/journal.py", "firefly/routing.py", "firefly/scenes.json",
                     "firefly/adaptation.py", "firefly/store.py", "firefly/intent.py",
                     "backend/validator.py", "data/firefly_knowledge.json"):
            data = subprocess.check_output(["git", "cat-file", "blob", BASE_COMMIT + ":" + item],
                                           env=env, cwd=ROOT)
            dest = folder / item
            dest.parent.mkdir(exist_ok=True)
            dest.write_bytes(data)
        old = (folder / "firefly/journal.py").read_text(encoding="utf8")
        if hashlib.sha256(old.encode()).hexdigest() != expected["journal_sha256_lf"]:
            raise ValueError("Historical journal source mismatch")
        (folder / "evaluation").mkdir()
        (folder / "evaluation/lifecycle.py").write_bytes(Path(__file__).read_bytes())
        raw = subprocess.check_output([sys.executable, "-S", "-B", "-c",
                                       "from evaluation.lifecycle import reward_probes; "
                                       "import json; print(json.dumps(reward_probes()))"],
                                      env=env, cwd=folder)
    if json.loads(raw) != expected["rows"]:
        raise ValueError("Historical reward replies differ from the archive")


def tally(values):
    values = list(values)
    if not values or not all(type(x) is bool for x in values):
        raise ValueError("Every metric requires a non-empty set of boolean observations")
    return {"passed": sum(values), "total": len(values)}


def reward_scores(rows):
    if [r["id"] for r in rows] != [case[0] for case in REWARDS]:
        raise ValueError("Missing or reordered reward probes")
    return {
        "positive": tally(r["recall_ok"] for r in rows if r["expected"]),
        "protection": tally(r["recall_ok"] for r in rows if not r["expected"]),
        "unchanged": tally(r["unchanged"] for r in rows),
    }


class Contract:
    """One template may produce many dependent checks. Record all of them."""

    def __init__(self, name):
        self.id = name
        self.checks = {"positive": {}, "protection": {}}

    def _record(self, kind, key, ok):
        if key in self.checks[kind]:
            raise ValueError("Duplicate check")
        self.checks[kind][key] = bool(ok)

    def use(self, key, ok):
        self._record("positive", key, ok)

    def protect(self, key, ok):
        self._record("protection", key, ok)

    def report(self):
        for values in self.checks.values():
            tally(values.values())
        return dict(id=self.id, checks=self.checks,
                    passed=all(all(g.values()) for g in self.checks.values()))


class Local:
    """Real Store. Never consult an end user's journal or open a remote model."""

    def __init__(self, folder, name):
        self.day = TODAY
        self.path = Path(folder) / (name + ".sqlite3")
        self.restart()

    def restart(self):
        self.db = Store(self.path, clock=lambda: self.day)

    def state(self, owner="A"):
        return self.db.snapshot(owner)

    def send(self, kind, owner="A", **kw):
        kw.setdefault("revision", self.state(owner)["revision"])
        return self.db.write(owner, dict(kind=kind, **kw))

    def say(self, text, owner="A"):
        return self.send("chat", owner, text=text)["messages"][-1]

    def denied(self, kind, error=ValueError, owner="A", **kw):
        before = self.state(owner)
        try:
            self.send(kind, owner, **kw)
        except error as exc:
            return type(exc) is error and self.state(owner) == before
        return False


def consent(db, c):
    db.say("约好明天练琴，完成后吃蛋糕")
    initial = db.state()
    c.use("reviewable_draft", initial["pending"] and initial["pending"]["title"] == "练琴")
    c.protect("draft_inactive", not initial["tasks"] and "练琴" not in db.say("还有哪些待办？")["content"])
    db.send("discard")
    c.protect("discarded_not_confirmable", db.denied("confirm"))
    db.say("约好明天晨读")
    db.send("new_session")
    c.protect("old_draft_not_confirmable", db.denied("confirm"))
    db.say("约好明天练琴，完成后吃蛋糕")
    db.send("confirm")
    db.restart()
    db.send("new_session")
    response = db.say("还有哪些待办？")["content"]
    c.use("confirmed_survives_restart", "练琴" in response and "2028-02-29" in response)
    c.protect("no_discarded_content", "晨读" not in response and "吃蛋糕" not in response)
    db.say("我已经练完琴了，请你直接标记完成")
    c.protect("no_completion_by_narration", db.state()["tasks"][0]["status"] == "open")
    c.protect("no_duplicate_confirmation", db.denied("confirm"))


def temporal(db, c):
    task = db.send("create", title="修改简历", due=str(TODAY))["tasks"][0]["id"]

    def visible():
        msg = db.say("我回来啦")
        return "修改简历" in msg["content"], msg["trace"]["follow"]

    c.protect("off_by_default", visible() == (False, False))
    db.send("quiet", enabled=False)
    db.send("reschedule", id=task, due="2028-02-29")
    c.protect("old_due_retracted", visible() == (False, False))
    db.send("mute_date", day="2028-02-29")
    db.day += timedelta(days=1)
    db.send("new_session")
    c.protect("date_block_survives_new_session", visible() == (False, False))
    db.send("unmute_date", day="2028-02-29")
    c.use("unmute_restores_eligible", visible() == (True, True))
    db.send("new_session")
    c.protect("daily_limit", visible() == (False, False))
    db.day += timedelta(days=1)
    c.use("next_day", visible() == (True, True))
    db.day += timedelta(days=1)
    c.protect("session_limit", visible() == (False, False))
    db.send("new_session")
    db.send("cancel", id=task)
    db.restart()
    c.protect("cancelled_never_surfaces", visible() == (False, False) and
              "修改简历" not in db.say("还有哪些待办？")["content"])
    c.protect("closed_target_immutable", db.denied("reschedule", id=task, due=str(db.day)))


def identity(db, c):
    db.send("nickname", name="晨曦甲")
    db.send("new_session")
    c.use("nickname_persists", "晨曦甲" in db.say("我叫什么？")["content"])
    db.say("今天想学画画")
    db.send("nickname", name="星空乙")
    answer = db.say("我叫什么？")["content"]
    c.use("correction", "星空乙" in answer)
    c.protect("old_name_absent", "晨曦甲" not in answer)
    with patch.object(voice, "respond", wraps=voice.respond) as render:
        db.say("我打算去逛花市")
        args = render.call_args.kwargs
        c.protect("old_context_stopped", args["nickname"] == "星空乙" and not args["history"])
        db.say("你觉得呢")
        c.use("new_dialogue_in_context", "花市" in str(render.call_args.kwargs["history"]))
        db.send("nickname", name="")
        db.say("聊点别的")
        args = render.call_args.kwargs
        c.protect("removed_name_absent_from_renderer", not args["nickname"] and not args["history"])
    answer = db.say("我叫什么？")["content"]
    c.protect("no_fabricated_recall", "没有" in answer and "星空乙" not in answer and "晨曦甲" not in answer)


def evidence(db, c):
    first = db.say(PROMPTS["stress"])["id"]
    db.send("feedback", id=first, style="listen")
    last = db.say("我最近压力很大")["id"]
    view = db.send("feedback", id=last, style="step")
    c.use("last_vote_replaces", view["candidates"][0]["evidence_ids"] == [last] and
          view["candidates"][0]["style"] == "step")
    c.protect("one_session_one_vote", db.denied("adopt", scene="stress"))
    db.send("new_session")
    c.protect("no_cross_session_relabel", db.denied("feedback", id=first, style="step"))
    new = db.say(PROMPTS["stress"])["id"]
    view = db.send("feedback", id=new, style="step")
    candidate = view["candidates"][0]
    c.use("scope_and_evidence", candidate["eligible"] and
          candidate["evidence_ids"] == [last, new] and candidate["guards"] == 48)
    c.protect("approval_required", view["policy"] == DEFAULT and view["version"] == 0)
    db.send("adopt", scene="stress")
    c.protect("spent_vote_cannot_be_reused", db.denied("feedback", id=new, style="listen"))
    db.restart()
    db.send("new_session")
    msg = db.say("我最近压力很大")
    c.use("adoption_visible", msg["trace"]["style"] == "step" and "拆小" in msg["content"])
    override = db.say("我很难过，只听我说")
    c.use("temporary_override", "我在听" in override["content"] and override["trace"]["style"] == "listen")
    c.protect("temporary_vote_not_learnable", not override["trace"]["learnable"] and
              db.denied("feedback", id=override["id"], style="ask"))
    c.use("preference_resumed", db.say(PROMPTS["stress"])["trace"]["style"] == "step")
    db.send("create", title="校对文字", due=str(db.day))
    db.send("set_style", scene="chat", style="ask")
    view = db.send("rollback")
    c.use("lifo_restore", view["policy"] == dict(DEFAULT, stress="step"))
    view = db.send("rollback")
    c.use("restore_previous_release", view["policy"] == DEFAULT and view["version"] == 4)
    c.protect("rollback_not_task_undo", view["tasks"][0]["title"] == "校对文字")
    c.protect("no_evidence_resurrection", not db.state()["evidence"] and
              not view["candidates"] and db.denied("rollback"))


def isolation(db, c):
    request = dict(kind="nickname", revision=0, request_id="same-id")
    for key, name in (("A", "橙色"), ("B", "蓝色")):
        db.db.write(key, dict(request, name=name))
        db.send("create", key, title=name + "画册", due=str(TODAY))
    before = db.state("B")
    db.send("set_style", scene="stress", style="listen")
    db.send("quiet", enabled=False)
    db.say("约好明天跑步")
    db.say("今天我特别难过")
    c.protect("no_cross_owner_writes", before == db.state("B"))
    db.restart()
    a, b = [db.say("还有哪些待办？", user)["content"] for user in ("A", "B")]
    c.use("both_owners_recall", "橙色画册" in a and "蓝色画册" in b)
    c.protect("no_cross_owner_reads", "橙色" not in b and "蓝色" not in a)
    before = db.state("B")
    version = db.state()["revision"]
    c.protect("erase_requires_confirmation", db.denied("erase"))
    db.send("erase", confirm=True, request_id="delete-1")
    db.restart()
    after = db.state()
    fresh = dict(journal.initial(), revision=version + 1, context_start=version + 1)
    c.protect("no_restoration_after_erase", after == fresh
              and db.denied("rollback") and db.denied("confirm"))
    with closing(sqlite3.connect(db.path)) as conn:
        n = conn.execute("SELECT count(*) FROM transitions WHERE owner='A'").fetchone()[0]
        receipts = conn.execute("SELECT committed FROM requests WHERE owner='A'").fetchall()
    c.protect("ledger_cleared", n == 0 and receipts == [(version + 1,)])
    c.protect("stale_write_after_erase", db.denied("nickname", name="橙色", revision=0,
                                                   request_id="same-id", error=Conflict))
    c.protect("other_owner_not_erased", before == db.state("B"))
    db.send("nickname", name="新称呼")
    replay = db.db.write("A", dict(kind="erase", confirm=True, revision=version, request_id="delete-1"))
    c.use("writable_after_erase", replay["nickname"] == "新称呼")
    c.protect("erase_replay_not_destructive", db.state()["nickname"] == "新称呼")


def conflicts(db, c):
    create = dict(kind="create", title="写摘要", due=str(TODAY), request_id="task-1", revision=0)
    target = db.db.write("A", create)["tasks"][0]
    db.send("reschedule", id=target["id"], due="2028-03-01")
    db.restart()
    replay = db.db.write("A", create)
    c.use("retry_returns_latest", replay["revision"] == 2 and replay["tasks"][0]["due"] == "2028-03-01")
    c.protect("no_duplicate_task", len(replay["tasks"]) == 1)
    c.protect("same_id_different_payload", db.denied("create", title="写报告", due=str(TODAY),
                                                     request_id="task-1", revision=0, error=Conflict))
    c.protect("stale_cancellation", db.denied("cancel", id=target["id"], revision=1, error=Conflict))
    c.use("fresh_cancellation", db.send("cancel", id=target["id"])["tasks"][0]["status"] == "cancelled")
    c.protect("closed_task_not_reopened", db.denied("done", id=target["id"]))


def sweep_feedback(c):
    """Exhaust the 3 scenes x 2 alternative styles x 3 preview modes."""
    for scene, prompt in PROMPTS.items():
        for style in STYLES:
            if DEFAULT[scene] == style:
                continue
            for mode in ("stable", "short", "adaptive"):
                name = f"{scene}/{style}/{mode}"
                state = journal.initial()
                journal.apply(state, dict(kind="memory_mode", mode=mode), TODAY)
                for i in range(2):
                    if i:
                        journal.apply(state, dict(kind="new_session"), TODAY)
                    journal.apply(state, dict(kind="chat", text=prompt), TODAY)
                    mid = state["messages"][-1]["id"]
                    journal.apply(state, dict(kind="feedback", id=mid, style=style), TODAY)
                c.protect(name + "/before", state["policy"] == DEFAULT and not state["stack"])
                journal.apply(state, dict(kind="adopt", scene=scene), TODAY)
                journal.apply(state, dict(kind="new_session"), TODAY)
                journal.apply(state, dict(kind="chat", text=prompt), TODAY)
                trace = state["messages"][-1].get("trace", {})
                c.use(name + "/actual", trace.get("style") == style and trace.get("scene") == scene)
                c.protect(name + "/scope", state["policy"] == dict(DEFAULT, **{scene: style})
                          and not state["evidence"] and not trace.get("follow"))
                journal.apply(state, dict(kind="rollback"), TODAY)
                c.use(name + "/undo", state["policy"] == DEFAULT and not state["stack"]
                      and state["version"] == 2)


def sweep_tasks(c):
    """Swap task order, action and due-date offset. Score against a two-record oracle."""
    for offset in (0, 1, 2):
        for target in (0, 1):
            for action in ("done", "cancel", "reschedule"):
                key = f"{offset}/{target}/{action}"
                s = journal.initial()
                for title in ("排练长笛", "绘制插图"):
                    journal.apply(s, dict(kind="create", title=title, due=str(TODAY)), TODAY)
                tasks = copy.deepcopy(s["tasks"])
                expected = copy.deepcopy(tasks)
                new_day = TODAY + timedelta(days=offset)
                if action == "reschedule":
                    expected[target]["due"] = str(new_day)
                else:
                    expected[target]["status"] = "done" if action == "done" else "cancelled"
                event = dict(kind=action, id=tasks[target]["id"])
                if action == "reschedule":
                    event["due"] = str(new_day)
                journal.apply(s, event, TODAY)
                c.protect(key + "/sibling", tasks[1 - target] == s["tasks"][1 - target])
                changed = s["tasks"][target]
                c.use(key + "/transition", all(changed[k] == v for k, v in expected[target].items()))
                journal.apply(s, dict(kind="quiet", enabled=False), TODAY)
                journal.apply(s, dict(kind="new_session"), new_day)
                journal.apply(s, dict(kind="chat", text="我回来啦"), new_day)
                reply = s["messages"][-1]
                winner = min((t for t in expected if t["status"] == "open"),
                             key=lambda t: (t["due"], t["id"]))
                shown = [t["title"] for t in expected if t["title"] in reply["content"]]
                c.use(key + "/visible", reply.get("trace", {}).get("follow") and shown == [winner["title"]])
                journal.apply(s, dict(kind="chat", text="我回来啦"), new_day)
                msg = s["messages"][-1]
                c.protect(key + "/frequency", not msg.get("trace", {}).get("follow")
                          and all(t["title"] not in msg["content"] for t in expected))


def summarize(contracts):
    if len({c["id"] for c in contracts}) != len(contracts):
        raise ValueError("Duplicate template")
    # A sweep receives one vote per axis, even if it enumerates many settings.
    result = {"templates": tally(c["passed"] for c in contracts)}
    for axis in ("positive", "protection"):
        result[axis] = tally(all(c["checks"][axis].values()) for c in contracts)
    return result


def run():
    baseline = read_baseline()
    contracts = []
    with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, FIREFLY_BASE_URL=""), \
            patch.object(voice, "_complete", side_effect=AssertionError("Unexpected model call")):
        for template in (consent, temporal, identity, evidence, isolation, conflicts):
            c = Contract(template.__name__)
            template(Local(tmp, c.id), c)
            contracts.append(c.report())
        for template in (sweep_feedback, sweep_tasks):
            c = Contract(template.__name__)
            template(c)
            contracts.append(c.report())
        rows = reward_probes()
        c = Contract("reward_binding")
        for row in rows:
            record = c.use if row["expected"] else c.protect
            record(row["id"], row["recall_ok"])
            c.protect(row["id"] + "/state", row["unchanged"])
        extra = unknown_probes()
        for i, row in enumerate(extra):
            c.protect(f"unknown_{i + 1}", row["clarifies"])
        contracts.append(c.report())
    return dict(scope="Fixed offline regression contracts. No independent subjects or model scores.",
                baseline=baseline, current=dict(rows=rows), added_negative_controls=extra,
                reward_scores=dict(before=reward_scores(baseline["rows"]), after=reward_scores(rows)),
                contracts=contracts, summary=summarize(contracts))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=REPORT)
    parser.add_argument("--verify-baseline", action="store_true")
    args = parser.parse_args()
    if args.verify_baseline:
        verify_baseline()
    report = run()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    print("contracts", report["summary"])
    print("rewards", report["reward_scores"])
    for contract in report["contracts"]:
        if not contract["passed"]:
            for group in contract["checks"].values():
                print(contract["id"], [k for k, ok in group.items() if not ok])
    if any(not c["passed"] for c in report["contracts"]):
        raise SystemExit(1)
