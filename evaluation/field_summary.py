"""Reconcile every archived trial with the sealed inputs. No grading overrides."""
from collections import Counter
import json

from . import field


REPORTS = field.ROOT / "reports"
STAGES = ("before", "round1", "blind", "after")


def load(name):
    return json.loads((REPORTS / (name + ".json")).read_bytes(), object_pairs_hook=field.unique)


def counts(rows):
    def changes(src, dst):
        return {
            "gained": [k for k, _, _, _, flags in rows if not flags[src] and flags[dst]],
            "lost": [k for k, _, _, _, flags in rows if flags[src] and not flags[dst]],
        }
    return dict(total=len(rows),
                passed={key: sum(flags[i] for *_, flags in rows) for i, key in enumerate(STAGES)},
                round1_vs_base=changes(0, 1), blind_vs_round1=changes(1, 2), blind_vs_base=changes(0, 2),
                after_vs_blind=changes(2, 3), after_vs_base=changes(0, 3),
                unresolved=[k for k, _, _, _, flags in rows if not flags[-1]])


def series(prefix, docs):
    runs = [load(prefix + "_" + stage) for stage in STAGES]
    actors = [d["user"] for d in docs]
    if any([x["actor"] for x in run] != actors for run in runs):
        raise ValueError("Inconsistent user order")
    rows = []
    paths, branches = set(), set()
    for i, doc in enumerate(docs):
        comparisons = [run[i] for run in runs]
        for result in comparisons:
            if (result["fingerprint"] != field.digest(doc) or result["journey_stages"] != len(doc["journey"])
                    or len(result["cases"]) != len(doc["cases"]) or not result["steps"].get("GET")):
                raise ValueError("Unexpected run or missing HTTP traffic for " + doc["user"])
        for j, (stage, area, priority, title, steps, checks) in enumerate(doc["cases"]):
            key = f"{doc['user']}-{j+1:02}"
            meta = dict(id=key, area=area, priority=priority, stage=stage, exploratory="探索" in title[:5])
            flags = []
            for result in comparisons:
                record = dict(result["cases"][j])
                outcome = record.pop("outcome")
                if (record != meta or not isinstance(outcome, dict) or
                        outcome.get("error") not in (None, "invalid", "conflict")):
                    raise ValueError(f"Invalid or unscorable row {key}")
                flags.append(not outcome)
            rows.append((key, doc["user"], area, priority, flags))
            paths.add(field.digest([doc["start"], sum(doc["journey"][:stage], []) + steps]))
            branches.add(field.digest(steps))
    result = counts(rows)
    result["distinct_paths"] = len(paths)
    result["distinct_branch_inputs"] = len(branches)
    for label, ix in (("actor", 1), ("area", 2), ("priority", 3)):
        result[label] = {k: counts([r for r in rows if r[ix] == k]) for k in sorted({r[ix] for r in rows})}
    result["traffic"] = {s: dict(sum((Counter(item["steps"]) for item in run), Counter()))
                         for s, run in zip(STAGES, runs)}
    return result, rows, paths, branches


def summarize():
    original = [field.read(u) for u in field.USERS]
    main, rows, paths, branches = series("field", original)
    main["diagnosis"] = counts(rows[:400])
    main["first_holdout"] = counts(rows[400:])
    failures = {r[0] for r in rows if not r[4][0]}
    issues = load("field_issues")
    if set(issues) != failures:
        raise ValueError("Every initial failure needs a review")
    main["baseline_review"] = dict(Counter(i["category"] for i in issues.values()))
    transfer, _, extra_paths, extra_branches = series("transfer_field", [field.probe(d) for d in original])
    return dict(main=main, transfer=transfer, identical_paths=len(paths & extra_paths),
                repeated_branch_inputs=len(branches & extra_branches))


if __name__ == "__main__":
    results = summarize()
    for group in ("main", "transfer"):
        print(group, results[group]["total"], results[group]["passed"])
    field.dump(REPORTS / "field_summary.json", results)
