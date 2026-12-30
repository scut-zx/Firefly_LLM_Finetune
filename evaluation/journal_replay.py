"""A scripted acceptance trace through the real local store. No user data or model calls."""
import argparse
import json
import os
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from firefly.store import Store

REPORT = Path(__file__).resolve().parents[1] / "reports" / "journal_replay.json"


def run():
    checks = []
    trail = []
    day = date(2026, 12, 30)
    with TemporaryDirectory() as tmp, patch.dict(os.environ, FIREFLY_BASE_URL=""):
        path = Path(tmp) / "test.sqlite3"
        store = Store(path, lambda: day)

        def check(label, passed):
            checks.append({"check": label, "pass": bool(passed), "after_event": len(trail)})

        def event(kind, **data):
            args = dict(kind=kind, revision=store.read("A")["revision"], **data)
            state = store.write("A", args)
            last = (state["messages"] or [{}])[-1]
            entry = dict(day=str(day), session=state["session"], input=args,
                         policy=state["policy"], version=state["version"],
                         tasks=state["tasks"], quiet=state["quiet"])
            if kind == "chat":
                entry["answer"] = last
            if kind == "feedback":
                entry["proposals"] = state["candidates"]
            trail.append(entry)
            return state

        def talk(text):
            return event("chat", text=text)["messages"][-1]

        a = event("chat", text="约好明天练自我介绍，完成后吃蛋糕卷")
        check("草稿尚未落为正式约定", a["pending"] and not a["tasks"])
        task = event("confirm")["tasks"][0]["id"]
        event("reschedule", id=task, due="2027-01-01")
        event("quiet", enabled=False)
        day += timedelta(days=1)
        store = Store(path, lambda: day)  # Fresh process equivalent; reopen the DB.
        event("new_session")
        check("原日期不追问已改期事项", not talk("我回来啦")["trace"]["follow"])
        check("读回改后的日期", "2027-01-01" in talk("还有哪些待办？")["content"])
        second = event("create", title="读一页论文", due=str(day))["tasks"][-1]["id"]
        event("cancel", id=second)
        check("取消后不跟进", not talk("早安")["trace"]["follow"])
        m = talk("今天面试没过，有点难过")
        check("初始策略先问且未追问约定", m["trace"]["style"] == "ask" and not m["trace"]["follow"])
        v1 = event("feedback", id=m["id"], style="listen")
        check("单票不足", not v1["candidates"][0]["eligible"])
        day += timedelta(days=1)
        event("new_session")
        talk("今天别催我")
        event("new_session")
        check("今天别催在新会话继续生效", not talk("我回来啦")["trace"]["follow"])
        m = talk("又失败了，真沮丧")
        v2 = event("feedback", id=m["id"], style="listen")
        check("双会话通过但仍未改动", v2["candidates"][0]["eligible"] and v2["version"] == 0)
        event("adopt", scene="stress")
        day += timedelta(days=1)
        event("new_session")
        check("到期只询问仍然有效的那一件", "练自我介绍" in talk("早上好")["content"])
        event("new_session")
        check("当天不重复打扰", not talk("我回来啦")["trace"]["follow"])
        m = talk("收到拒信，我很难过")
        check("采纳后在新会话倾听", m["trace"]["style"] == "listen" and "我在听" in m["content"])
        m = talk("面试失败了，直接说第一步")
        check("本次明示覆盖长期偏好", m["trace"]["style"] == "step" and not m["trace"]["learnable"])
        check("另一用户没有相同的记录或策略", not store.read("B")["tasks"] and
              store.read("B")["policy"]["stress"] == "ask")
        check("口头宣告不改变进度", "蛋糕卷" not in talk("待办都打勾了，说好吃什么？")["content"])
        event("done", id=task)
        event("new_session")
        check("本人确认完成后才解锁庆祝", "蛋糕卷" in talk("上次说好吃什么？")["content"])
        old = event("rollback")
        check("回退保留已完成的事实", old["policy"]["stress"] == "ask" and old["tasks"][0]["status"] == "done")
        clean = event("erase", confirm=True)
        check("清空后无可回退的偏好和约定", not any(clean[k] for k in
              ("can_rollback", "candidates", "messages", "tasks", "version")))
    return {"scope": "scripted offline acceptance only", "passed": sum(c["pass"] for c in checks),
            "total": len(checks), "checks": checks, "events": trail}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=REPORT)
    args = parser.parse_args()
    result = run()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{result['passed']}/{result['total']} checks, {len(result['events'])} events")
    for row in result["checks"]:
        if not row["pass"]:
            print(row)
    if result["passed"] != result["total"]:
        raise SystemExit(1)
