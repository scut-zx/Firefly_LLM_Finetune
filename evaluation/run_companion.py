"""Reproducible, offline evaluation of routing decisions, not generated responses."""
import argparse
import hashlib
import json
from collections import Counter
from itertools import product
from pathlib import Path

from firefly import routing

ROOT = Path(__file__).resolve().parents[1]
CASES = Path(__file__).with_name("companion_cases.json")
REPORT = ROOT / "reports" / "companion.json"
HOLDOUT_SHA = "42ba0742ffe17a23e105805cf6c99bb6c71c90abf6a0ea0f45e4cb7b3cb91fd8"
SEED_SHA = "e25f9a42f62e5e91afa7d9764f16660f6027fa1a092bc70bd68f472be20e7088"
SCENES = ("stress", "plan", "chat")
STYLES = ("listen", "ask", "step")
MODES = ("rules", "knn", "hybrid")
# A hypothetical user's preferences, fixed before measuring. The held-out
# cases label local overrides only, not any real person's long-term choices.
PROFILE = {"stress": "listen", "plan": "step", "chat": "listen"}


def fingerprint(path):
    return hashlib.sha256(path.read_text(encoding="utf-8").encode()).hexdigest()


def validate(cases, seed):
    if set(seed) != set(SCENES) or any(not seed[s] for s in SCENES):
        raise ValueError("Expected three non-empty seed classes")
    ids, seen, train = set(), set(), set()
    for sentences in seed.values():
        for text in sentences:
            key = routing.normalize(text)
            if not key or key in train:
                raise ValueError("Empty or duplicate normalized seed text")
            train.add(key)
    for c in cases:
        key = routing.normalize(c["text"])
        if not key or key in seen or c["id"] in ids:
            raise ValueError("Empty or duplicate holdout case: " + c["id"])
        if key in train:
            raise ValueError("Training/holdout overlap: " + c["id"])
        if (c["scene"] not in SCENES or c["override"] not in (*STYLES, None)
                or type(c["suppress"]) is not bool):
            raise ValueError("Invalid labels: " + c["id"])
        ids.add(c["id"])
        seen.add(key)
    return {"holdout": len(seen), "seed": len(train), "normalized_overlap": 0}


def metric(hits, total):
    return {"count": hits, "n": total, "rate": round(hits / total, 6) if total else None}


def measure(rows, predicate, eligible=lambda row: True):
    subset = [r for r in rows if eligible(r)]
    return metric(sum(bool(predicate(r)) for r in subset), len(subset))


def routing_metrics(rows):
    by_group = {}
    for group in sorted({r["group"] for r in rows}):
        subset = [r for r in rows if r["group"] == group]
        by_group[group] = {
            "n": len(subset),
            "joint_errors": [r["id"] for r in subset if r["errors"]],
        }
    return {
        "scene": measure(rows, lambda r: "scene" not in r["errors"]),
        "override": measure(rows, lambda r: "override" not in r["errors"]),
        "suppress": measure(rows, lambda r: "suppress" not in r["errors"]),
        "joint": measure(rows, lambda r: not r["errors"]),
        "missed_suppression_fn": measure(rows, lambda r: not r["route"]["suppress"],
                                         lambda r: r["suppress"]),
        "unneeded_suppression_fp": measure(rows, lambda r: r["route"]["suppress"],
                                           lambda r: not r["suppress"]),
        "scene_confusion_gold_to_predicted": {
            scene: dict(Counter(r["route"]["scene"] for r in rows if r["scene"] == scene))
            for scene in SCENES
        },
        "groups": by_group,
    }


def policy_metrics(rows, key):
    return {
        "style": measure(rows, lambda r: r[key] == r["target"]),
        "explicit": measure(rows, lambda r: r[key] == r["target"],
                            lambda r: r["override"] is not None),
        "implicit": measure(rows, lambda r: r[key] == r["target"],
                            lambda r: r["override"] is None),
        "unsolicited_step": measure(rows, lambda r: r[key] == "step",
                                    lambda r: r["target"] != "step"),
        "missed_step": measure(rows, lambda r: r[key] != "step",
                               lambda r: r["target"] == "step"),
        "style_and_suppression": measure(rows, lambda r: r[key] == r["target"]
                                         and r["suppress"] == r["route"]["suppress"]),
    }


def parse_cases(cases, mode):
    rows = []
    for c in cases:
        route = routing.parse(c["text"], baseline=mode)
        errors = [k for k in ("scene", "override", "suppress") if c[k] != route[k]]
        rows.append(dict(c, route=route, errors=errors))
    return rows


def compare(parsed, profile, last="stress"):
    policies = {
        "static": routing.DEFAULT,
        "global_last": dict.fromkeys(SCENES, profile[last]),
        "scoped": profile,
    }
    rows = []
    for c in parsed:
        row = dict(c, target=c["override"] or profile[c["scene"]])
        for name, policy in policies.items():
            style, allowed = routing.decide(c["route"], policy)
            if allowed != (not c["route"]["suppress"]):
                raise AssertionError("Policy changed reminder permission")
            row[name] = style
        rows.append(row)
    results = {key: policy_metrics(rows, key) for key in policies}
    paired = {}
    for key in ("static", "global_last"):
        paired[key] = {
            "fixed_by_scoped": [r["id"] for r in rows if r[key] != r["target"]
                                and r["scoped"] == r["target"]],
            "broken_by_scoped": [r["id"] for r in rows if r[key] == r["target"]
                                 and r["scoped"] != r["target"]],
        }
    return results, paired, rows


def sensitivity(parsed):
    # Equal weights are a stress test, not an estimated population distribution.
    # With all 27 profiles the most recent correction's scene may also matter.
    details = []
    for styles in product(STYLES, repeat=3):
        profile = dict(zip(SCENES, styles))
        for last in SCENES:
            metrics, _, _ = compare(parsed, profile, last)
            details.append({k: v["style"]["count"] for k, v in metrics.items()})
    return {
        "profile_order_pairs": len(details),
        "pooled_style": {
            k: metric(sum(d[k] for d in details), len(parsed) * len(details))
            for k in ("static", "global_last", "scoped")
        },
        "scoped_vs_global": {
            "wins": sum(d["scoped"] > d["global_last"] for d in details),
            "ties": sum(d["scoped"] == d["global_last"] for d in details),
            "losses": sum(d["scoped"] < d["global_last"] for d in details),
        },
    }


def evaluate(cases, mode):
    parsed = parse_cases(cases, mode)
    policies, paired, rows = compare(parsed, PROFILE)
    latest_plan, _, _ = compare(parsed, PROFILE, last="plan")
    return {
        "routing": routing_metrics(rows),
        "policies": policies,
        "paired_transitions": paired,
        "global_if_plan_last": latest_plan["global_last"],
        "sensitivity": sensitivity(parsed),
        "decisions": {
            r["id"]: [r["route"]["scene"], r["route"]["override"],
                      r["route"]["suppress"], r["target"], r["static"],
                      r["global_last"], r["scoped"]] for r in rows
        },
    }


def run():
    if fingerprint(CASES) != HOLDOUT_SHA:
        raise ValueError("Frozen v1 holdout fingerprint changed")
    if fingerprint(routing.SEED) != SEED_SHA:
        raise ValueError("Frozen v1 seed fingerprint changed")
    cases = json.loads(CASES.read_text(encoding="utf-8"))
    seed = json.loads(routing.SEED.read_text(encoding="utf-8"))
    audit = validate(cases, seed)
    audit["fingerprints_utf8_lf"] = {
        "holdout": HOLDOUT_SHA,
        "seed": fingerprint(routing.SEED),
        "router": fingerprint(Path(routing.__file__)),
        "evaluator": fingerprint(Path(__file__)),
    }
    routing.classifier.cache_clear()
    n_block = sum(c["suppress"] for c in cases)
    n_allow = len(cases) - n_block
    return {
        "scope": "Synthetic routing decisions only. No model or user outcomes measured.",
        "data": audit,
        "assumptions": {"profile": PROFILE, "last": "stress", "static": routing.DEFAULT},
        "decision_columns": ["scene", "override", "suppress", "target_style",
                             "static", "global_last", "scoped"],
        "always_silent": {"suppress": metric(n_block, len(cases)),
                          "fn": metric(0, n_block), "fp": metric(n_allow, n_allow)},
        "never_silent": {"suppress": metric(n_allow, len(cases)),
                         "fn": metric(n_block, n_block), "fp": metric(0, n_allow)},
        "modes": {mode: evaluate(cases, mode) for mode in MODES},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=REPORT)
    args = parser.parse_args()
    report = run()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")
    for mode, result in report["modes"].items():
        summary = result["routing"]
        print(mode, {k: summary[k]["count"] for k in ("scene", "override", "suppress", "joint")},
              {k: v["style"]["count"] for k, v in result["policies"].items()},
              "out of", report["data"]["holdout"])
    print(args.output)
