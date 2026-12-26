"""A one-shot offline paired release review. Never edits the live policy."""
import argparse
import json
import os
from collections import defaultdict, Counter
from pathlib import Path
from unittest.mock import patch

from firefly import contender, intent, routing
from . import gate, pairs, return_replay

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "evaluation/release_contract.json"
REPORT = ROOT / "reports/release.json"
HASHES = {
    "language": "f4a882173858aa603044b2a38d30db10c1ea063b416550061155d64b3d84af05",
    "actions": "85385b5ebe9d1f45a261604405d401ba836d62706f92d95078855660a090a8fa",
    "challenger": "311a6792a0a0d0d8c864264ad2f00489c6cdfd2c68f5123221566e4d1976c87d",
    "baseline": "9ee14b46d950afbe61e090d38b512b8bf299384d357f0fb3960f79486851e3bf",
}
SIDES = ("a", "b")


def inputs():
    dev = [s for group in pairs.read(routing.SEED).values() for s in group]
    dev += [s["text"] for s in pairs.read(ROOT / "evaluation/companion_cases.json")]
    for source in ["frozen_pairs", "quiet_acceptance", "return_pairs", "return_transfer"]:
        dev += [p[k]["text"] for p in pairs.read(ROOT / "evaluation" / (source + ".json")) for k in SIDES]
    known = {routing.normalize(s) for s in dev}
    files = {k: ROOT / "evaluation" / f"sealed_{k}.json" for k in ("language", "actions")}
    files.update(challenger=Path(contender.__file__), baseline=Path(intent.__file__))
    if {k: pairs.fingerprint(p) for k, p in files.items()} != HASHES:
        raise ValueError("Review version changed. Refreeze new data separately after development.")
    source = {k: pairs.read(files[k]) for k in ("language", "actions")}
    counts = Counter(routing.normalize(p[k]["text"]) for rows in source.values() for p in rows for k in SIDES)
    excluded = defaultdict(list)
    prepared = {}
    for suite, rows in source.items():
        prepared[suite] = []
        if len({p["id"] for p in rows}) != len(rows):
            raise ValueError("Duplicate pair")
        for p in rows:
            if any(not routing.normalize(p[k]["text"]) or routing.normalize(p[k]["text"]) in known
                   or counts[routing.normalize(p[k]["text"])] > 1 for k in SIDES):
                excluded[suite].append(p["id"])
                continue
            for side in SIDES:
                item = p[side]
                if suite == "actions":
                    if len(item["follow"]) != 4 or not all(type(x) is bool for x in item["follow"]):
                        raise ValueError("Need four gold probes")
                elif (item["scene"] not in routing.SCENES or item["override"] not in (*routing.STYLES, None)
                      or type(item["suppress"]) is not bool):
                    raise ValueError("Invalid gold labels")
            if all(p["a"][k] == p["b"][k] for k in (pairs.KEYS if suite == "language" else ("follow",))):
                raise ValueError("Not a contrast")
            prepared[suite].append(p)
    return prepared, dict(excluded)


def language(row, fn):
    predicted = fn(row["text"])
    return {k: predicted[k] for k in pairs.KEYS}


def scores(suite, pair, predictions):
    out = defaultdict(list)
    if suite == "language":
        joint = []
        for k in SIDES:
            actual, expected = predictions[k], pair[k]
            joint.append(all(expected[name] == actual[name] for name in pairs.KEYS))
            out[expected["scene"] + "_joint"].append(joint[-1])
            out["scene"].append(actual["scene"] == expected["scene"])
            if expected["override"] is not None:
                out["explicit_instruction"].append(actual["override"] == expected["override"])
            key = "quiet_recall" if expected["suppress"] else "normal_specificity"
            out[key].append(actual["suppress"] == expected["suppress"])
        out["joint_pair"] = [all(joint)]
    else:
        joint = []
        for k in SIDES:
            for predicted, expected in zip(predictions[k], pair[k]["follow"]):
                joint.append(predicted == expected)
                out["allowed_visit" if expected else "silent_visit"].append(joint[-1])
        if len(joint) != 8:
            raise ValueError("Missing action probes")
        out["return_pair"] = [all(joint)]
    return out


def compare(suite, items):
    rows, raw, slices, log = defaultdict(dict), defaultdict(Counter), defaultdict(Counter), []
    primary = "joint_pair" if suite == "language" else "return_pair"
    safety, veto = (("quiet_recall", "no_new_false_permit") if suite == "language"
                    else ("silent_visit", "no_new_intrusion"))
    for pair in items:
        observations = []
        for policy in (None, contender):
            if suite == "language":
                response = {k: language(pair[k], (policy or intent).parse) for k in SIDES}
            else:
                response = {k: return_replay.observe(pair[k]["text"], candidate=policy) for k in SIDES}
            observations.append(response)
        old, new = (scores(suite, pair, p) for p in observations)
        incident = False
        for name, values in old.items():
            got = new[name]
            if not values or len(got) != len(values):
                raise ValueError("Missing score")
            rows[name][pair["id"]] = (sum(values) / len(values), sum(got) / len(got))
            regressed = sum(a and not b for a, b in zip(values, got))
            raw[name].update(n=len(values), before=sum(values), after=sum(got),
                             broken=regressed, fixed=sum(b and not a for a, b in zip(values, got)))
            if name == safety:
                incident = regressed > 0
                rows[veto][pair["id"]] = (1, int(not incident))
        a, b = old[primary][0], new[primary][0]
        slices[pair["group"]].update(n=1, before=int(a), after=int(b), incidents=int(incident))
        log.append(dict(id=pair["id"], group=pair["group"], before=observations[0], after=observations[1],
                        incident=incident, passed=[a, b]))
    return rows, dict(raw), dict(slices), log


def run():
    prepared, excluded = inputs()
    cfg = pairs.read(CONFIG)
    metrics, outputs, expected = {}, {}, defaultdict(list)
    with patch.dict(os.environ, FIREFLY_BASE_URL=""):
        for suite, items in prepared.items():
            # Freeze eligibility from labels, prior to calling either policy.
            for pair in items:
                gold = {k: pair[k] if suite == "language" else pair[k]["follow"] for k in SIDES}
                active = scores(suite, pair, gold)
                for name in active:
                    expected[name].append(pair["id"])
                for key, risk in (("quiet_recall", "no_new_false_permit"), ("silent_visit", "no_new_intrusion")):
                    if key in active:
                        expected[risk].append(pair["id"])
            rows, micro, groups, log = compare(suite, items)
            metrics.update(rows)
            outputs[suite] = dict(pairs=len(items), micro=micro, groups=groups, records=log)
    args = {k: cfg[k] for k in ("primary", "margins", "hard", "min_gain", "alpha",
                                "min_clusters", "seed", "draws", "looks")}
    decision = gate.evaluate_gate(metrics, expected=expected, **args)
    declines = [k for k, v in decision["metrics"].items() if v["delta"] is not None and v["delta"] < 0]
    status = "blocked" if cfg["require_no_observed_decrease"] and declines else decision["status"]
    return dict(scope="Offline policy comparison only. Synthetic contrast pairs; no production updates.",
                status=status, observed_declines=declines, excluded=excluded,
                contract=cfg, frozen=HASHES, decision=decision, suites=outputs)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=REPORT)
    parser.add_argument("--enforce", action="store_true", help="Nonzero exit unless eligible for review")
    options = parser.parse_args()
    result = run()
    options.output.parent.mkdir(exist_ok=True, parents=True)
    options.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    print(result["status"], result["observed_declines"], result["excluded"])
    for suite, block in result["suites"].items():
        print(suite, block["micro"])
    if options.enforce and result["status"] != "pass":
        raise SystemExit(2 if result["status"] == "blocked" else 3)
