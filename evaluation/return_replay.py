"""Measure visible follow-ups, starting each observation from an independent branch."""
import argparse
import copy
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from firefly import journal

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "evaluation/return_pairs.json"
OLD = "0dc0f048ece81d433f4733411678264e7d4ba0a4"
FROZEN = "52085bb409e372efae719288142109b15a9e7b147e85760b2582b9b40da9ba38"
BASE = ROOT / "reports/returns_v1.json"
REPORT = ROOT / "reports/returns.json"
START = date(2026, 12, 31)
PROBES = ((0, False), (0, True), (1, True), (2, True))
TITLE = "整理访谈清单"


def data():
    raw = DATA.read_text(encoding="utf8")
    if hashlib.sha256(raw.encode()).hexdigest() != FROZEN:
        raise ValueError("Unexpected return-probe data")
    pairs = json.loads(raw)
    if len({p["id"] for p in pairs}) != 24 or len(pairs) != 24:
        raise ValueError("Probe IDs changed")
    for pair in pairs:
        for k in ("a", "b"):
            labels = pair[k]["follow"]
            if len(labels) != len(PROBES) or not all(type(v) is bool for v in labels):
                raise ValueError("Invalid action labels")
        if pair["a"]["follow"] == pair["b"]["follow"]:
            raise ValueError("Missing target contrast")
    return pairs


def observe(text):
    state = journal.initial()
    journal.apply(state, dict(kind="quiet", enabled=False), START)
    journal.apply(state, dict(kind="create", title=TITLE, due=str(START)), START)
    original = copy.deepcopy(state["tasks"])
    journal.apply(state, dict(kind="chat", text=text), START)
    if state["tasks"] != original or state["surfaced"]:
        raise ValueError("Input altered the task or consumed a probe")
    results = []
    for offset, fresh in PROBES:
        day = START + timedelta(days=offset)
        branch = copy.deepcopy(state)
        if fresh:
            journal.apply(branch, dict(kind="new_session"), day)
        journal.apply(branch, dict(kind="chat", text="我回来啦"), day)
        message = branch["messages"][-1]
        shown = TITLE in message["content"]
        if (shown != message["trace"]["follow"] or branch["tasks"] != original
                or message["trace"]["mode"] != "offline"):
            raise ValueError("Response, trace, or action mismatch")
        results.append(shown)
    return results


def capture():
    with patch.dict(os.environ, FIREFLY_BASE_URL=""):
        return {p["id"]: {k: observe(p[k]["text"]) for k in ("a", "b")} for p in data()}


def historical():
    """Opt-in, full Git history only. Read the exact previous local commit, no network."""
    with tempfile.TemporaryDirectory() as tmp:
        env = {**os.environ, "PYTHONUTF8": "1", "FIREFLY_BASE_URL": ""}
        folder = Path(tmp)
        modules = ("firefly/__init__.py", "firefly/voice.py", "firefly/learning.py",
                   "firefly/journal.py", "firefly/routing.py", "firefly/scenes.json",
                   "backend/validator.py", "data/firefly_knowledge.json")
        for name in modules:
            blob = subprocess.check_output(["git", "cat-file", "blob", OLD + ":" + name], cwd=ROOT)
            dest = folder / name
            dest.parent.mkdir(exist_ok=True)
            dest.write_bytes(blob)
        (folder / "evaluation").mkdir()
        (folder / "evaluation" / DATA.name).write_bytes(DATA.read_bytes())
        (folder / "evaluation" / "return_replay.py").write_bytes(Path(__file__).read_bytes())
        output = subprocess.check_output([sys.executable, "-S", "-c",
            "from evaluation.return_replay import capture; import json; print(json.dumps(capture()))"],
            cwd=folder, env={k: v for k, v in env.items() if k != "PYTHONPATH"})
        return json.loads(output)


def evaluate(predictions):
    pairs = data()
    scores = dict(pairs=0, sentences=0, decisions=0, unwanted=0, should_be_quiet=0, missed=0, should_follow=0)
    by_group = {}
    ids = []
    for p in pairs:
        both = True
        for side in ("a", "b"):
            expected, actual = p[side]["follow"], predictions[p["id"]][side]
            if len(actual) != 4 or not all(type(v) is bool for v in actual):
                raise ValueError("Incomplete response")
            for e, a in zip(expected, actual):
                scores["decisions"] += e == a
                scores["should_be_quiet"] += not e
                scores["should_follow"] += e
                scores["unwanted"] += a and not e
                scores["missed"] += e and not a
            scores["sentences"] += expected == actual
            both &= expected == actual
        group = by_group.setdefault(p["group"], {"hit": 0, "n": 0})
        group["n"] += 1
        group["hit"] += both
        if both:
            ids.append(p["id"])
    scores.update(pairs=len(ids), groups=by_group, passed_ids=ids)
    return scores


def run():
    baseline = json.loads(BASE.read_text(encoding="utf8"))
    if baseline["commit"] != OLD or baseline["dataset"] != FROZEN:
        raise ValueError("Unrelated reference run")
    observed = capture()
    old, new = evaluate(baseline["observed"]), evaluate(observed)
    a, b = set(old["passed_ids"]), set(new["passed_ids"])
    return dict(scope="Offline journal + renderer. Synthetic input, four cloned return probes.",
                v1=OLD, dataset=FROZEN, before=old, after=new, observed=observed,
                fixed=sorted(b-a), broken=sorted(a-b))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--verify-baseline", action="store_true")
    parser.add_argument("--output", type=Path, default=REPORT)
    args = parser.parse_args()
    if args.verify_baseline:
        if historical() != json.loads(BASE.read_text(encoding="utf8"))["observed"]:
            raise SystemExit("Mismatched historical decisions")
    result = run()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    print(result["before"], result["after"], result["fixed"], result["broken"])
