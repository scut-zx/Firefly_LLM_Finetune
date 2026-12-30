"""Deterministic, local-only field scenarios. One real HTTP server and temporary DB per actor.

The final state is scored after each branch, not after each assertion.
Run as python -S -m evaluation.field. No access to users' local journals.
"""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from copy import deepcopy
from datetime import date, timedelta
from hashlib import sha256
import http.client
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch
from urllib.parse import quote
from zipfile import ZipFile

from firefly.__main__ import server
from firefly import studio, voice
from firefly.store import Conflict, Store

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "evaluation/field_cases"
MANIFEST = CASES / "manifest.json"
BASE = "e9a5893c1c21e210fde22b2349899213cfb3a780"
FIRST = "6e45555e77d3466fc4e453ac89eaafcac54c984c"
BLIND = "59ec1c0d0f73c148124c30bc1c1877dff7abf8a1"
PROBES = ROOT / "evaluation/field_transfer"
SEALED = {
    "a": "7adfc3a5948aa8c21dd9324f3ba3dd73c70008ec19d2ab9dd0abfb2e17534b30",
    "b": "0e79d79a8ae9a00a45a6b63cffac1d1be2e1bbee18722780d596549640c387aa",
    "c": "0412edf46188e1abf0d9199b53164d27830eecf1c5f76d9733f082ea28d46e8d",
    "d": "c4b7227bebc5c80cd5df63631fa8b5293ff0ec79c2d8e5391fffeaeb45497356",
}
AREAS = set("persona privacy memo task reward quiet dialogue feedback mission retry input identity".split())
CONDITIONS = set("has lacks any len min max ne regex".split())
USERS = ["u%02d" % n for n in range(1, 21)]
CODES = {200: None, 400: "bad_request", 403: "forbidden", 404: "not_found",
         409: "conflict", 413: "oversize", 422: "invalid", 503: "unavailable"}


def unique(pairs):
    obj = dict(pairs)
    if len(pairs) != len(obj):
        raise ValueError("Duplicate key in scenario")
    return obj


def canonical(v):
    return json.dumps(v, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def digest(v):
    return sha256(canonical(v).encode()).hexdigest()


def dump(path, obj):
    dest = Path(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf8")


def read(actor):
    doc = json.loads((CASES / (actor + ".json")).read_text(encoding="utf-8-sig"), object_pairs_hook=unique)
    repair = CASES / ("repair-" + actor + ".json")
    if repair.is_file():
        # Two setup journeys could not be materialized on the reference commit.
        # The separately saved correction may not change any branch or oracle.
        update = json.loads(repair.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)
        if set(update) != {"journey", "reason"} or len(update["journey"]) != len(doc["journey"]):
            raise ValueError("Only a same-length setup repair is allowed")
        doc["journey"] = update["journey"]
    if actor != doc["user"] or len(doc["cases"]) != 25 or len(doc["journey"]) < 4:
        raise ValueError(f"{actor} malformed user or length")
    return validate(doc)


def probe(doc):
    """An independent set of six fresh starts per actor. Never use a journey snapshot."""
    i = USERS.index(doc["user"]) // 5
    block = "abcd"[i]
    data = (PROBES / (block + ".json")).read_bytes()
    if sha256(data).hexdigest() != SEALED[block]:
        raise ValueError(f"Transfer block {block} changed")
    rows = json.loads(data, object_pairs_hook=unique)
    if set(rows) != set(USERS[5*i:5*i+5]) or any(len(v) != 6 for v in rows.values()):
        raise ValueError("Unexpected distribution of probes")
    return validate(dict(doc, user="t"+doc["user"][1:], cases=rows[doc["user"]], journey=[]))


def validate(doc):
    actor = doc["user"]
    date.fromisoformat(doc["start"])
    names = set()
    for i, case in enumerate(doc["cases"], 1):
        stage, area, priority, title, events, tests = case
        if (type(stage) is not int or not 0 <= stage <= len(doc["journey"]) or area not in AREAS
                or priority not in ("P0", "P1", "P2") or not title or title in names
                or not isinstance(events, list) or not events or not isinstance(tests, dict) or not tests):
            raise ValueError(f"{actor}/{i} invalid structure")
        names.add(title)
        for path, spec in tests.items():
            if not path or (isinstance(spec, dict) and (not spec or spec.keys()-CONDITIONS)):
                raise ValueError(f"{actor}/{i} invalid assertion")
            if path == "error" and spec not in ("conflict", "invalid"):
                raise ValueError(f"{actor}/{i} unexpected error expectation")
            if isinstance(spec, dict):
                for op, wanted in spec.items():
                    if op in ("has", "lacks", "any") and (
                            not isinstance(wanted, list) or not wanted or
                            not all(isinstance(x, str) and x for x in wanted)):
                        raise ValueError(f"{actor}/{i} invalid substring test")
                    if op == "regex":
                        re.compile(wanted)
    return doc


def at(row, key):
    for part in key.split("."):
        if isinstance(row, dict):
            row = row.get(part)
        elif isinstance(row, list) and re.fullmatch("-?[0-9]+", part) and -len(row) <= int(part) < len(row):
            row = row[int(part)]
        else:
            return None
    return row


def match(actual, expected):
    if not isinstance(expected, dict):
        return type(actual) is type(expected) and actual == expected
    if actual is None:
        return False
    size = len(actual) if isinstance(actual, (list, dict, str)) else actual
    text = actual if isinstance(actual, str) else canonical(actual)
    for key, wanted in expected.items():
        if key == "has" and not all(x in text for x in wanted):
            return False
        if key == "any" and not any(x in text for x in wanted):
            return False
        if key == "lacks" and any(x in text for x in wanted):
            return False
        if key == "regex" and not re.search(wanted, text):
            return False
        if key == "ne" and actual == wanted:
            return False
        if key == "len" and (not isinstance(actual, (list, dict, str)) or size != wanted):
            return False
        if key == "min" and size < wanted:
            return False
        if key == "max" and size > wanted:
            return False
        if key not in CONDITIONS:
            raise ValueError("Unknown condition")
    return True


def assistant(state):
    return next((m for m in reversed(state["messages"]) if m["role"] == "assistant"), {})


def resolve(x, state):
    if isinstance(x, dict):
        return {k: resolve(v, state) for k,v in x.items()}
    if isinstance(x, list):
        return [resolve(v, state) for v in x]
    if not isinstance(x, str) or not x.startswith("$"):
        return x
    if x in ("$today", "$tomorrow", "$after"):
        return str(date.fromisoformat(state["today"]) + timedelta(days=("$today","$tomorrow","$after").index(x)))
    if x == "$reply":
        return assistant(state)["id"]
    if x == "$active":
        return state["studio"]["active"]
    if x == "$stale":
        return state["revision"]-1
    ref = re.fullmatch(r"\$(card|task)(\d+)", x)
    if ref:
        rows = state["tasks"] if ref[1] == "task" else state["studio"]["roster"]
        return rows[int(ref[2])]["id"]
    return x


def clip(value):
    text = value if isinstance(value, str) else canonical(value)
    if len(text) <= 180:
        return value
    return text[:100] + "…" + text[-60:]


class Runner:
    def __init__(self, doc, root, app):
        self.path = root / "journal.sqlite3"
        self.httpd = app
        self.day = date.fromisoformat(doc["start"])
        self.who = "self"
        self.last = {}
        self.cookies = {}
        self.seq = 0
        self.count = Counter()
        self.reopen()
        self.state = self.readback()
        self.card = None

    def reopen(self):
        self.store = Store(self.path, clock=lambda: self.day)
        if self.httpd:
            self.httpd.store = self.store

    def call(self, method, url, event=None):
        self.count[method] += 1
        with closing(http.client.HTTPConnection("127.0.0.1", self.httpd.server_port, timeout=12)) as c:
            c.request(method, url, None if event is None else canonical(event).encode(),
                      {"Cookie":self.cookies.get(self.who, ""), "Content-Type":"application/json"})
            with closing(c.getresponse()) as r:
                if r.getheader("Set-Cookie"):
                    self.cookies[self.who] = r.getheader("Set-Cookie").split(";")[0]
                return r.status, json.loads(r.read())

    def readback(self):
        if not self.httpd:
            return self.store.read(self.who)
        status, data = self.call("GET", "/api/state")
        if status != 200:
            raise RuntimeError("state read failed")
        return data

    def capture(self):
        # No concurrent DB users. All connections close before responses.
        return (self.path.read_bytes(), self.day, self.who, self.last.copy(), self.cookies.copy(), self.seq)

    def restore(self, checkpoint):
        blob,self.day,self.who,last,cookies,self.seq = checkpoint
        self.cookies, self.last = cookies.copy(), last.copy()
        self.path.write_bytes(blob)
        self.card = None
        self.state = self.readback()

    def step(self, step):
        self.count["steps"] += 1
        if isinstance(step, str):
            step = {"kind":"chat", "text":step}
        if "days" in step:
            self.day += timedelta(days=step["days"])
        elif "owner" in step:
            self.who = step["owner"]
        elif "restart" in step:
            self.reopen()
        elif "export" in step:
            idx = resolve(step["export"], self.state)
            if self.httpd:
                status, self.card = self.call("GET","/api/card?id="+quote(idx))
                return CODES[status]
            try:
                self.card = studio.export(self.store.snapshot(self.who), idx)
                return None
            except ValueError:
                return "not_found"
        elif step != {"read": True}:
            retry = step == {"retry": True}
            if retry:
                payload = self.last[self.who]
            else:
                self.seq += 1
                payload = resolve(step, self.state)
                payload.setdefault("revision", self.state["revision"])
                payload.setdefault("request_id", "trial-" + str(self.seq))
                self.last[self.who] = payload
            previous = self.state
            if self.httpd:
                status, body = self.call("POST", "/api/event", payload)
            else:
                try:
                    status, body = 200, self.store.write(self.who, payload)
                except Conflict:
                    status = 409
                except ValueError:
                    status = 422
            self.count[str(status)] += 1
            if status == 200:
                self.state = body
                return None
            self.state = self.readback()
            if self.state != previous:
                return "rejected_but_mutated"
            return CODES.get(status, "unexpected_http")
        self.state = self.readback()
        return None

    def play(self, events, expected):
        for i,event in enumerate(events, 1):
            try:
                code = self.step(event)
            except (IndexError, KeyError) as exc:
                return {"step":i, "error":"missing_prerequisite", "exception":str(exc)}
            except Exception as exc:
                return {"step":i, "error":"uncaught", "exception":type(exc).__name__}
            if code and (i != len(events) or expected.get("error") != code):
                return {"step":i, "error":code, "expected":expected.get("error")}
        values = dict(self.state, reply=assistant(self.state).get("content"),
                      trace=assistant(self.state).get("trace"), card=self.card, error=code)
        failed = {}
        for path, spec in expected.items():
            actual = at(values, path)
            try:
                wanted = resolve(spec, self.state)
                if not match(actual, wanted):
                    failed[path] = {"actual":clip(actual), "expected":wanted}
            except (IndexError, KeyError, TypeError) as exc:
                return {"error":"check_invalid","field":path, "exception":type(exc).__name__}
        return {"mismatch":failed} if failed else {}


@contextmanager
def sandbox(folder, http):
    if not http:
        yield None
        return
    with server(0, folder / "journal.sqlite3") as app:
        thread = Thread(target=app.serve_forever, args=(.02,), daemon=True)
        thread.start()
        try:
            yield app
        finally:
            app.shutdown()
            thread.join()


def run_user(doc, http=False):
    with TemporaryDirectory(prefix="ff-field-") as tmp, sandbox(Path(tmp), http) as app:
        env = Runner(doc, Path(tmp), app)
        checkpoints = [env.capture()]
        for i, stage in enumerate(doc["journey"], 1):
            failure = env.play(stage, {})
            if failure:
                return dict(actor=doc["user"], setup_error=failure, stage=i)
            checkpoints.append(env.capture())
        details = []
        for i,(stage,area,p,title,events,checks) in enumerate(doc["cases"], 1):
            env.restore(checkpoints[stage])
            failure = env.play(events, checks)
            details.append(dict(id=f"{doc['user']}-{i:02}", stage=stage, area=area, priority=p,
                                exploratory="探索" in title[:5], outcome=failure))
        return dict(actor=doc["user"], fingerprint=digest(doc), journey_stages=len(checkpoints)-1,
                    steps=dict(env.count), cases=details)


def run(names=USERS, http=False, workers=3, frozen=True, transfer=False):
    docs = [read(user) for user in names]
    if frozen:
        hashes = json.loads(MANIFEST.read_text(encoding="utf8"))["users"]
        for doc in docs:
            if hashes[doc["user"]] != digest(doc):
                raise ValueError("Scenario changed: "+doc["user"])
    if transfer:
        docs = [probe(doc) for doc in docs]
    with patch.dict(os.environ, FIREFLY_BASE_URL="", FIREFLY_MODEL="", FIREFLY_API_KEY=""), \
            patch.object(voice, "_complete", side_effect=AssertionError("model calls disabled")), \
            ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(lambda doc: run_user(doc, http), docs))


def archive(names, http, workers, revision=BASE, transfer=False):
    """Load just the pinned local Git baseline in an isolated offline subprocess."""
    with TemporaryDirectory(prefix="ff-reference-") as folder:
        root = Path(folder)
        raw = subprocess.check_output(["git","archive","--format=zip",revision,"firefly","backend/validator.py",
                                       "data/firefly_knowledge.json"],cwd=ROOT,
                                      env=dict(os.environ, GIT_NO_LAZY_FETCH="1"))
        with ZipFile(io.BytesIO(raw)) as bundle:
            bundle.extractall(root)
        dest = root / "evaluation"
        dest.mkdir()
        (dest / "field.py").write_bytes(Path(__file__).read_bytes())
        (dest / "field_cases").mkdir()
        for f in [MANIFEST] + [CASES / (user+".json") for user in names] + list(CASES.glob("repair-*.json")):
            (dest / "field_cases" / f.name).write_bytes(f.read_bytes())
        args = [sys.executable, "-S", "-m", "evaluation.field","--users",*names,
                "--workers",str(workers),"--output","reference.json"]
        if transfer:
            (dest / PROBES.name).mkdir()
            for f in PROBES.glob("*.json"):
                (dest / PROBES.name / f.name).write_bytes(f.read_bytes())
            args.append("--transfer")
        if http:
            args.append("--http")
        subprocess.run(args, cwd=root, check=True, env=dict(os.environ,PYTHONPATH="",PYTHONUTF8="1"))
        return json.loads((root/"reference.json").read_text(encoding="utf8"))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--users",nargs="+",choices=USERS,default=USERS)
    parser.add_argument("--http",action="store_true")
    parser.add_argument("--workers",type=int,default=3)
    ref = parser.add_mutually_exclusive_group()
    ref.add_argument("--baseline",action="store_true")
    ref.add_argument("--round1",action="store_true")
    ref.add_argument("--blind",action="store_true",help="Check out the second freeze in a temporary directory")
    parser.add_argument("--transfer",action="store_true")
    parser.add_argument("--strict",action="store_true",help="Return failure on any unmet expectation")
    parser.add_argument("--verify",type=Path,help="Require an exact match with an archived run")
    parser.add_argument("--author-check",action="store_true")
    parser.add_argument("--output",type=Path,required=True)
    opts=parser.parse_args()
    if len(set(opts.users)) != len(opts.users):
        parser.error("Each user may appear only once")
    if opts.verify and opts.verify.resolve() == opts.output.resolve():
        parser.error("Use distinct paths for verification and output")
    revision = FIRST if opts.round1 else BLIND if opts.blind else BASE
    result = (archive(opts.users,opts.http,opts.workers,revision,opts.transfer)
              if opts.baseline or opts.round1 or opts.blind else
              run(opts.users,opts.http,opts.workers,not opts.author_check,opts.transfer))
    dump(opts.output,result)
    for item in result:
        fails = [r["id"] for r in item.get("cases",[]) if r["outcome"]]
        print(item["actor"],item.get("setup_error",len(fails)),*fails,flush=True)
    if any("setup_error" in i for i in result):
        raise SystemExit("Invalid journey")
    outcomes = [case["outcome"] for i in result for case in i["cases"]]
    failed = sum(bool(o) for o in outcomes)
    print(f"{len(outcomes)-failed}/{len(outcomes)} passed; {failed} unmet expectations")
    if any(o.get("error") not in (None, "invalid", "conflict") for o in outcomes):
        raise SystemExit("Unscorable branch or unexpected runtime error")
    if opts.verify and canonical(result) != canonical(json.loads(opts.verify.read_bytes(), object_pairs_hook=unique)):
        raise SystemExit("Results changed from " + str(opts.verify))
    if opts.strict and failed:
        raise SystemExit("Unmet expectations")


if __name__ == "__main__":
    main()
