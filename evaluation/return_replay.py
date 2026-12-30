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
OLD = "0dc0f048ece81d433f4733411678264e7d4ba0a4"
SUITES = {
    "initial": ("return_pairs", "52085bb409e372efae719288142109b15a9e7b147e85760b2582b9b40da9ba38",
                "returns_v1", "returns_current"),
    "transfer": ("return_transfer", "818d0907b75c41af2ef9b5e8b8c47c2ee485a91689cf067f416245d45cd7019a",
                 "transfer_v1", "transfer_current"),
    "acceptance": ("quiet_acceptance", "ec12e928ce4d76d4afbe8d982d016a4c346e7193c10541c2e2883177e1311116",
                   "acceptance_v1", "acceptance"),
}


def files(suite):
    data, digest, base, report = SUITES[suite]
    return (ROOT / "evaluation" / (data + ".json"), digest,
            ROOT / "reports" / (base + ".json"), ROOT / "reports" / (report + ".json"))


START = date(2026, 12, 31)
PROBES = ((0, False), (0, True), (1, True), (2, True))
TITLE = "整理访谈清单"


def data(suite="acceptance"):
    path, digest, _, _ = files(suite)
    raw = path.read_text(encoding="utf8")
    if hashlib.sha256(raw.encode()).hexdigest() != digest:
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


def observe(text, candidate=None):
    state = journal.initial()
    journal.apply(state, dict(kind="quiet", enabled=False), START)
    journal.apply(state, dict(kind="create", title=TITLE, due=str(START)), START)
    original = copy.deepcopy(state["tasks"])
    extra = {"candidate": candidate} if candidate is not None else {}
    journal.apply(state, dict(kind="chat", text=text), START, **extra)
    if state["tasks"] != original or state["surfaced"]:
        raise ValueError("Input altered the task or consumed a probe")
    results = []
    for offset, fresh in PROBES:
        day = START + timedelta(days=offset)
        branch = copy.deepcopy(state)
        if fresh:
            journal.apply(branch, dict(kind="new_session"), day)
        journal.apply(branch, dict(kind="chat", text="我回来啦"), day, **extra)
        message = branch["messages"][-1]
        shown = TITLE in message["content"]
        if (shown != message["trace"]["follow"] or branch["tasks"] != original
                or message["trace"]["mode"] != "offline"):
            raise ValueError("Response, trace, or action mismatch")
        results.append(shown)
    return results


def capture(suite="acceptance"):
    with patch.dict(os.environ, FIREFLY_BASE_URL=""):
        return {p["id"]: {k: observe(p[k]["text"]) for k in ("a", "b")} for p in data(suite)}


def historical(suite="acceptance"):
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
        dataset = files(suite)[0]
        (folder / "evaluation" / dataset.name).write_bytes(dataset.read_bytes())
        (folder / "evaluation" / "return_replay.py").write_bytes(Path(__file__).read_bytes())
        output = subprocess.check_output([sys.executable, "-S", "-c",
            f"from evaluation.return_replay import capture; import json; print(json.dumps(capture({suite!r})))"],
            cwd=folder, env={k: v for k, v in env.items() if k != "PYTHONPATH"})
        return json.loads(output)


def evaluate(predictions, suite="acceptance"):
    pairs = data(suite)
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


def run(suite="acceptance"):
    _, frozen, reference, _ = files(suite)
    baseline = json.loads(reference.read_text(encoding="utf8"))
    if baseline["commit"] != OLD or baseline["dataset"] != frozen:
        raise ValueError("Unrelated reference run")
    observed = capture(suite)
    old, new = evaluate(baseline["observed"], suite), evaluate(observed, suite)
    a, b = set(old["passed_ids"]), set(new["passed_ids"])
    return dict(scope="Offline journal + renderer. Synthetic input, four cloned return probes.",
                v1=OLD, dataset=frozen, before=old, after=new, observed=observed,
                fixed=sorted(b-a), broken=sorted(a-b))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--verify-baseline", action="store_true")
    parser.add_argument("--suite", choices=SUITES, default="acceptance")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    _, _, reference, default = files(args.suite)
    output = args.output or default
    if args.verify_baseline:
        if historical(args.suite) != json.loads(reference.read_text(encoding="utf8"))["observed"]:
            raise SystemExit("Mismatched historical decisions")
    result = run(args.suite)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    print(result["before"], result["after"], result["fixed"], result["broken"])
