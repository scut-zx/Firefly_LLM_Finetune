"""Re-score archived PR1 decisions. No models, current routing code, or network."""
import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "reports/probe_audit.json"
PROBES = ("same_session", "today_new", "tomorrow_new", "day_after_new")
FIELDS = ("scene", "override", "suppress")
SIDES = ("a", "b")
DAYS = ("今天", "明天", "后天")
FROZEN = {
    "quiet_acceptance": "ec12e928ce4d76d4afbe8d982d016a4c346e7193c10541c2e2883177e1311116",
    "frozen_pairs": "879ecc51a101c780cc5300f7d142b9794d57af0af5ec5d37f432d361fc4deb09",
}


def read(path, expected=None):
    text = (ROOT / path).read_text(encoding="utf8")
    if expected and hashlib.sha256(text.encode()).hexdigest() != expected:
        raise ValueError("Changed evaluation set: " + path)
    return json.loads(text)


def time_rule(text):
    """Post-hoc diagnostic, with no IDs or annotations passed as features."""
    show = [True] * 4
    for clause in re.split(r"[，,；;。.!！?？\n]", text):
        for veto in re.finditer(r"(?:别|不要|不用|不必|无需|勿).{0,2}?(?:催|问|提醒)", clause):
            days = re.findall("|".join(DAYS), clause[:veto.start()])
            if days:
                for index in ((0, 1), (2,), (3,))[DAYS.index(days[-1])]:
                    show[index] = False
            else:
                show[0] = False
    return show


def profile(target):
    """Classify by the *labelled* number of dates, never by model output."""
    full = int(not target[0] and not target[1]) + int(not target[2]) + int(not target[3])
    if full >= 2:
        return "multi_day"
    if full == 1:
        return "single_day"
    return "session_only" if not target[0] else "no_pause"


def paired(before, after):
    if before.keys() != after.keys():
        raise ValueError("Different units in a paired comparison")
    fixed = [key for key in before if after[key] and not before[key]]
    broken = [key for key in before if before[key] and not after[key]]
    return dict(n=len(before), before=sum(before.values()), after=sum(after.values()),
                fixed=fixed, broken=broken, net=len(fixed) - len(broken))


def counts(values):
    # A positive decision means a user-visible follow-up.
    cells = Counter(values)
    return dict(n=sum(cells.values()), correct=cells[True, True] + cells[False, False],
                quiet=cells[False, False] + cells[False, True], unwanted=cells[False, True],
                follow=cells[True, False] + cells[True, True], missed=cells[True, False])


def calendar_score(items, predictions):
    if set(predictions) != {p["id"] for p in items} or len(predictions) != len(items):
        raise ValueError("Missing or duplicated calendar IDs")
    units = dict(pair={}, sentence={}, probe={}, quiet={}, follow={})
    cells, durations, at, matched = [], {}, {}, {}
    group_pair = {}
    for p in items:
        pid = p["id"]
        for k in SIDES:
            sid = pid + "." + k
            actual, gold = predictions[pid][k], p[k]["follow"]
            if any(len(v) != len(PROBES) or any(type(z) is not bool for z in v)
                   for v in (actual, gold)):
                raise ValueError("Expected exactly four Boolean labels for " + sid)
            units["sentence"][sid] = actual == gold
            group = durations.setdefault(profile(gold), [])
            for name, y, z in zip(PROBES, gold, actual):
                cell_id = sid + "." + name
                units["probe"][cell_id] = y == z
                units["follow" if y else "quiet"][cell_id] = y == z
                cells.append((y, z))
                group.append((y, z))
                at.setdefault(name, []).append((y, z))
        units["pair"][pid] = all(units["sentence"][pid + "." + k] for k in SIDES)
        group_pair.setdefault(p["group"], []).append(units["pair"][pid])
        for i, name in enumerate(PROBES):
            split = "flip" if p["a"]["follow"][i] != p["b"]["follow"][i] else "same"
            matched.setdefault(split, []).append(all(
                units["probe"][pid + "." + k + "." + name] for k in SIDES))
    score = counts(cells)
    score.update(pairs=sum(units["pair"].values()), sentences=sum(units["sentence"].values()),
                 by_horizon={k: counts(v) for k, v in at.items()},
                 by_scope={k: counts(v) for k, v in durations.items()},
                 by_topic={k: dict(correct=sum(v), n=len(v)) for k, v in group_pair.items()},
                 aligned={k: dict(correct=sum(v), n=len(v)) for k, v in matched.items()})
    return score, units


def calendar():
    items = read("evaluation/quiet_acceptance.json", FROZEN["quiet_acceptance"])
    old, new = read("reports/acceptance_v1.json"), read("reports/acceptance.json")
    if (old["commit"] != new["v1"] or old["dataset"] != FROZEN["quiet_acceptance"]
            or new["dataset"] != old["dataset"]):
        raise ValueError("Mismatched versions or datasets")
    choices = dict(v1=old["observed"], pr1=new["observed"])
    for name, predict in (("always", lambda _: [True] * 4),
                          ("never", lambda _: [False] * 4), ("time_rule", time_rule)):
        choices[name] = {p["id"]: {k: predict(p[k]["text"]) for k in SIDES} for p in items}
    scores, units = {}, {}
    for name, result in choices.items():
        scores[name], units[name] = calendar_score(items, result)
    for name, key in (("v1", "before"), ("pr1", "after")):
        s, src = scores[name], new[key]
        for ours, theirs in (("correct", "decisions"), ("pairs", "pairs"), ("sentences", "sentences"),
                             ("unwanted", "unwanted"), ("missed", "missed"), ("quiet", "should_be_quiet"),
                             ("follow", "should_follow")):
            if s[ours] != src[theirs]:
                raise ValueError(f"Recorded calendar summary disagrees with {name} {ours}")
    return dict(scores=scores, delta={k: paired(v, units["pr1"][k]) for k, v in units["v1"].items()},
                time_rule_to_pr1=paired(units["time_rule"]["pair"], units["pr1"]["pair"]))


def routing():
    items = read("evaluation/frozen_pairs.json", FROZEN["frozen_pairs"])
    saved = read("reports/pairs.json")
    by_id = {row["id"]: row for row in saved["cases"]}
    if (len(by_id) != len(items) or len(saved["cases"]) != len(items)
            or saved["files"]["frozen_pairs.json"] != FROZEN["frozen_pairs"]):
        raise ValueError("Mismatched routing cases")
    units, scores = {}, {}
    for name in ("hybrid", "clause"):
        u = units[name] = {k: {} for k in ("pair", "sentence", *FIELDS, "quiet", "allow")}
        buckets, signatures = {}, Counter()
        for p in items:
            pid = p["id"]
            for k in SIDES:
                side = pid + "." + k
                target = {f: p[k][f] for f in FIELDS}
                row = by_id[pid][k]
                if target != row["expected"] or p[k]["text"] != row["text"]:
                    raise ValueError("Prediction-label mismatch on " + side)
                z = row["predictions"][name]
                errors = [f for f in FIELDS if target[f] != z[f]]
                if errors:
                    signatures["+".join(errors)] += 1
                for f in FIELDS:
                    u[f][side] = f not in errors
                u["sentence"][side] = not errors
                u["quiet" if target["suppress"] else "allow"][side] = u["suppress"][side]
            u["pair"][pid] = all(u["sentence"][pid + "." + k] for k in SIDES)
            buckets.setdefault(p["group"], []).append(u["pair"][pid])
        scores[name] = dict(groups={k: dict(n=len(v), correct=sum(v)) for k, v in buckets.items()},
                            error_patterns=dict(signatures))
        if sum(u["pair"].values()) != saved["methods"][name]["pairs"]:
            raise ValueError("Routing pair total disagrees with the report")
    delta = {k: paired(v, units["clause"][k]) for k, v in units["hybrid"].items()}
    return dict(scores=scores, delta=delta)


def run():
    return dict(scope="PR1 archived synthetic labels and decisions, not a new acceptance set",
                fingerprints=FROZEN, calendar=calendar(), routing=routing())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=REPORT)
    args = parser.parse_args()
    data = run()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    for label, result in data["calendar"]["scores"].items():
        print(label, "probe hits", result["correct"], "sentences", result["sentences"],
              "pairs", result["pairs"], "unwanted", result["unwanted"], "missed", result["missed"])
