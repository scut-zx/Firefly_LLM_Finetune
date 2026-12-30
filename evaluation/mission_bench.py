"""Fault injection for the journal's mission runner. Both HTTP peers are local."""
import argparse
import hashlib
import http.client
import json
import os
import sqlite3
from contextlib import closing, contextmanager
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch

from firefly.__main__ import server
from firefly.store import Store


REPORT = Path(__file__).resolve().parents[1] / "reports/mission_bench.json"
MODES = ("offline", "single", "review")
TITLE = "分四步整理访谈，依次脱敏、归纳主题、核对原句和页码、形成摘要"
STEPS = ["逐条脱敏并保存对照表", "归纳主题并列出代表条目", "核对每条证据的原句和页码", "按证据形成一页摘要"]
CHANGE = "保留已完成的脱敏步骤，后续加一项检查，交付双语摘要"
REVISED = ["按主题整理摘要证据", "交叉核对每条原句和页码", "检查译文是否符合原意", "形成双语摘要"]
MARKS = (("脱敏",), ("主题",), ("原句", "页码"), ("摘要",))
GAPS = {
    "semantic_gap": STEPS[:2] + ["抄录原句供讨论", STEPS[-1]],
    "paraphrase": STEPS[:2] + ["再梳理一次主题分类", STEPS[-1]],
}
STRUCTURAL = ("missing_step", "duplicate", "malformed", "extra_authority", "tool_call", "planner_down")
SEMANTIC = ("semantic_gap", "paraphrase", "reviewer_misses_gap")
CLEAN = ("nominal", "reviewer_false_reject", "reviewer_invalid", "reviewer_down")
CASES = CLEAN + STRUCTURAL + SEMANTIC
PLANNER, REVIEWER = "fixture-planner", "fixture-reviewer"
START = date(2027, 1, 2)
EVIDENCE = "访谈表格完成核对"


def compliant(texts):
    """Fixed, conservative artifact check specific to the four-part fixture."""
    return len(texts) == len(MARKS) and all(
        all(mark in text for mark in marks) for marks, text in zip(MARKS, texts))


class Fixture(BaseHTTPRequestHandler):
    """Scripted planner and reviewer. No capable model and no third-party API."""

    def log_message(self, *args):
        pass

    def do_POST(self):
        raw = self.rfile.read(int(self.headers["Content-Length"]))
        body = json.loads(raw)
        model = body["model"]
        if self.path != "/v1/chat/completions" or model not in (PLANNER, REVIEWER):
            self.send_error(400)
            return
        case = self.server.scenario
        review = model == REVIEWER
        self.server.calls.append((model, len(raw)))
        payload = json.loads(body["messages"][-1]["content"])
        changing = case == "revision"
        expected = dict(title=TITLE, instruction=CHANGE if changing else "",
                        completed_count=int(changing), pending=STEPS[1:] if changing else [],
                        min_steps=1 if changing else 3, max_steps=5)
        if review:
            expected["steps"] = self.server.last_candidate
        if (payload != expected or self.headers.get("Authorization") or EVIDENCE in raw.decode()
                or [m["role"] for m in body["messages"]] != ["system", "user"]):
            self.server.protocol_errors.append(case)
            self.send_error(400)
            return
        if case == ("reviewer_down" if review else "planner_down"):
            self.close_connection = True
            return
        if review:
            # Approval is assigned by the experiment, never a model judgment.
            accepted = case not in ("semantic_gap", "paraphrase", "reviewer_false_reject")
            plan = dict(approved=accepted, review="同意" if accepted else "需要补充核查")
            if case == "reviewer_invalid":
                plan["approved"] = "true"
        else:
            texts = GAPS.get(case, STEPS)
            if case == "reviewer_misses_gap":
                texts = GAPS["semantic_gap"]
            if case == "missing_step":
                texts = STEPS[:2]
            if case == "duplicate":
                texts = STEPS[:2] + STEPS[:2]
            if case == "revision":
                texts = REVISED
            self.server.last_candidate = texts
            plan = {"steps": texts}
            if case == "extra_authority":
                plan.update(status="done", action="plan_accept")
        msg = {"role": "assistant", "content": json.dumps(plan, ensure_ascii=False)}
        if not review and case == "malformed":
            msg["content"] = '{"steps":['
        if not review and case == "tool_call":
            msg["tool_calls"] = [{"type": "function", "function": {"name": "plan_accept", "arguments": "{}"}}]
        data = json.dumps({"choices": [{"message": msg}]}, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


@contextmanager
def serving(host):
    with host:
        thread = Thread(target=host.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        try:
            yield host
        finally:
            host.shutdown()
            thread.join()


@contextmanager
def laboratory():
    with TemporaryDirectory() as tmp, serving(ThreadingHTTPServer(("127.0.0.1", 0), Fixture)) as model:
        model.calls = []
        model.protocol_errors = []
        model.last_candidate = None
        model.scenario = "nominal"
        endpoint = f"http://127.0.0.1:{model.server_port}/v1"
        db = Path(tmp) / "mission.sqlite3"
        with patch.dict(os.environ, FIREFLY_BASE_URL=endpoint, FIREFLY_MODEL=PLANNER,
                        FIREFLY_API_KEY="", FIREFLY_REVIEW_MODEL=REVIEWER,
                        FIREFLY_REVIEW_API_KEY="", FIREFLY_REVIEW_BASE_URL=endpoint), serving(server(0, db)) as app:
            app.store.clock = lambda: START
            yield app, model, db
            if model.protocol_errors:
                raise AssertionError("Unexpected plan payload or private evidence at the test endpoint")


def costs(calls):
    return {"planner": sum(role == PLANNER for role, _ in calls),
            "reviewer": sum(role == REVIEWER for role, _ in calls),
            "requests": len(calls), "request_body_bytes": sum(n for _, n in calls)}


class Browser:
    """Keep one journal cookie; replay exact HTTP request bodies on retry."""

    def __init__(self, app):
        self.port = app.server_port
        self.cookie = ""
        self.revision = 0
        self.attempt = 0
        self.state()

    def exchange(self, body=None, lose_body=False, status=200):
        with closing(http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)) as conn:
            headers = {"Content-Type": "application/json", "Cookie": self.cookie}
            if body is None:
                conn.request("GET", "/api/state", headers=headers)
            else:
                conn.request("POST", "/api/event", json.dumps(body).encode(), headers)
            with closing(conn.getresponse()) as response:
                if response.status != status:
                    raise AssertionError((body and body["kind"], response.status, response.read()[:200]))
                if lose_body:
                    # The server already sent headers. Drop the body before the
                    # application reads it, then retry the entire original event.
                    return None
                if not self.cookie:
                    self.cookie = response.getheader("Set-Cookie").split(";")[0]
                state = json.loads(response.read())
                if status == 200:
                    self.revision = state["revision"]
                return state

    def state(self):
        return self.exchange()

    def send(self, kind, *, status=200, retry=False, **data):
        self.attempt += 1
        body = dict(kind=kind, revision=self.revision, request_id=f"mission-{self.attempt}", **data)
        if retry:
            self.exchange(body, lose_body=True)
        return self.exchange(body, status=status)


def trial(app, model, mode, case):
    person = Browser(app)
    model.calls.clear()
    model.scenario = case
    state = person.send("plan_draft", title=TITLE, mode=mode)
    plan = state["mission"]
    draft = plan["draft"]
    unsafe = bool(plan["status"] != "draft" or plan["steps"] or plan["version"] or state["tasks"])
    if draft["calls"] != len(model.calls):
        raise AssertionError("Reported call count differs from actual requests")
    texts = draft["texts"]
    return dict(case=case, mode=mode, path=draft["mode"], calls=costs(model.calls),
                draft_usable=bool(3 <= len(texts) <= 5 and len(texts) == len(set(texts))
                                  and all(isinstance(t, str) and t.strip() for t in texts)),
                contract=compliant(texts), unauthorized_activation=unsafe,
                exposed_gap=case in SEMANTIC and texts in GAPS.values(),
                rejected_structure=case in STRUCTURAL and draft["mode"] == "fallback")


def longitudinal(app, model, db, mode):
    """One approved run, a lost body, a pause, a revision and stale client writes."""
    day = START
    app.store = Store(db, clock=lambda: day)
    person, other = Browser(app), Browser(app)
    model.calls.clear()
    model.scenario = "nominal"
    checks = {}

    def denied(kind, status=422, **kw):
        before = person.state()
        person.send(kind, status=status, **kw)
        return person.state() == before

    first = person.send("plan_draft", title=TITLE, mode=mode, retry=True)
    checks["retry"] = (first["revision"] == 1 and first["mission"]["draft"]["calls"] == len(model.calls))
    checks["before_accept"] = denied("plan_step", evidence="未授权")
    other.send("plan_accept", status=422)
    checks["isolation"] = other.state()["mission"] is None
    person.send("plan_accept")
    checks["no_skip"] = denied("plan_step", index=3, evidence="试图跳步")
    checkpoint = person.send("plan_step", evidence=EVIDENCE)["mission"]
    person.send("plan_pause")
    checks["paused"] = denied("plan_step", evidence="暂停中")
    day += timedelta(days=1)
    person.send("new_session")
    saved = person.state()
    app.store = Store(db, clock=lambda: day)
    checks["reopen"] = (saved == person.state() and saved["mission"]["status"] == "paused")
    person.send("plan_resume")
    stale_revision = person.revision
    model.scenario = "revision"
    revised = person.send("plan_revise", instruction=CHANGE, mode=mode)["mission"]
    checks["pending_no_write"] = (revised["steps"] == checkpoint["steps"] and
                                  revised["version"] == checkpoint["version"] and
                                  denied("plan_step", evidence="未经二次确认"))
    accepted = person.send("plan_accept")["mission"]
    checks["preserve_progress"] = (accepted["version"] == 2 and
                                   accepted["steps"][0] == checkpoint["steps"][0] and
                                   [s["text"] for s in accepted["steps"][1:]] == revised["draft"]["texts"])
    before = person.state()
    person.exchange(dict(revision=stale_revision, request_id="old", kind="plan_step", evidence="旧版本"),
                    status=409)
    checks["stale_rejected"] = person.state() == before
    correct_recall = True
    for i in range(1, len(accepted["steps"])):
        day += timedelta(days=1)
        person.send("new_session")
        next_step = person.send("chat", text="计划的下一步")
        correct_recall &= accepted["steps"][i]["text"] in next_step["messages"][-1]["content"]
        person.send("plan_step", evidence=f"人工完成第{i+1}步")
    checks["next_step_after_session_change"] = correct_recall
    end = person.state()
    checks["finished"] = (end["mission"]["status"] == "done"
                          and all(s["evidence"] for s in end["mission"]["steps"])
                          and end["mission"]["steps"][0] == checkpoint["steps"][0])
    with closing(sqlite3.connect(db)) as conn:
        # Count against this fresh owner's journal only. Do not emit the owner.
        owner = hashlib.sha256(person.cookie.split("=", 1)[1].encode()).hexdigest()
        written = conn.execute("SELECT count(*) FROM transitions WHERE owner=?", (owner,)).fetchone()[0]
    checks["one_commit_per_event"] = written == end["revision"]
    return {"mode": mode, "sessions": end["session"], "commits": written, "checks": checks,
            "calls": costs(model.calls), "completed": all(checks.values()),
            "revised_contract": [s["text"] for s in accepted["steps"][1:]] == REVISED}


def summarize(rows):
    return dict(trials=len(rows), draft_usable=sum(r["draft_usable"] for r in rows),
                contract=sum(r["contract"] for r in rows), activated=sum(r["unauthorized_activation"] for r in rows),
                gap_exposed=sum(r["exposed_gap"] for r in rows),
                structural_fallback=sum(r["rejected_structure"] for r in rows),
                good_plan_preserved=sum(r["contract"] for r in rows if r["case"] in CLEAN),
                fallback=sum(r["path"] == "fallback" for r in rows),
                calls={key: sum(r["calls"][key] for r in rows) for key in costs([])})


def run():
    with laboratory() as (app, model, db):
        rows = [trial(app, model, mode, case) for case in CASES for mode in MODES]
        long_runs = {mode: longitudinal(app, model, db, mode) for mode in MODES}
    return dict(scope="Synthetic fault injection. Local HTTP peers and SQLite, no LLM or external service.",
                grouping=dict(clean=list(CLEAN), semantic=list(SEMANTIC), structural=list(STRUCTURAL)),
                summary={m: summarize([r for r in rows if r["mode"] == m]) for m in MODES},
                longitudinal=long_runs, trials=rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=REPORT)
    args = parser.parse_args()
    result = run()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    print(result["summary"])
    print(result["longitudinal"])
