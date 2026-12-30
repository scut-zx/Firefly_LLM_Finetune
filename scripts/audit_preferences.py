"""Audit historical Firefly preferences. Output references for review, never training rows."""

import argparse
import hashlib
import json
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULTS = {
    "pairs": ROOT / "data/dpo_preference_pairs_ready.json",
    "train": ROOT / "data/firefly_train.json",
    "val": ROOT / "data/firefly_val.json",
    "test": ROOT / "data/firefly_test.json",
    "eval": ROOT / "evaluation/test_cases.json",
}
TURN = re.compile(r"<\|im_start\|>(system|user|assistant)\r?\n(.*?)<\|im_end\|>\s*", re.S)
STRATEGIES = {"contrastive_manual", "training_data_degraded", "self_critique"}


def normalized(value):
    """Conservative duplicate key. Deliberately ignore punctuation and spacing."""
    if not isinstance(value, str):
        return ""
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", value).casefold())


def questions(row):
    """Accept plain text or complete ChatML turns, optionally ending in an assistant cue."""
    if not isinstance(row, dict):
        return []
    prompt = row.get("prompt", row.get("instruction"))
    if not normalized(prompt):
        return []
    if "<|im_start|>" not in prompt and "<|im_end|>" not in prompt:
        return [prompt]
    turns, cursor = [], 0
    text = prompt.strip()
    while cursor < len(text):
        if text[cursor:] == "<|im_start|>assistant":
            break
        match = TURN.match(text, cursor)
        if not match or "<|im_start|>" in match[2] or not normalized(match[2]):
            return []
        turns.append((match[1], match[2]))
        cursor = match.end()
    if turns and turns[0][0] == "system":
        turns.pop(0)
    if not turns or turns[-1][0] != "user" or any(
        role != ("assistant" if i % 2 else "user") for i, (role, _) in enumerate(turns)
    ):
        return []
    return [value for role, value in turns if role == "user"]


def _validated_split(name, rows):
    if not isinstance(rows, list) or not rows:
        raise ValueError(f"{name}: expected a non-empty JSON array")
    for number, row in enumerate(rows, 1):
        turns = questions(row)
        if not turns:
            raise ValueError(f"{name}[{number}]: invalid prompt or instruction")
        if any(k in row and not isinstance(row[k], str) for k in ("input", "output")):
            raise ValueError(f"{name}[{number}]: input and output must be strings")
        yield row, turns


def audit(pairs, protected, train=None):
    """Indices are one-based. Exact counts precede the stricter normalized filters."""
    if not protected or not isinstance(pairs, list) or not pairs:
        raise ValueError("Non-empty preferences and protected splits are required")
    splits = {name: list(_validated_split(name, rows)) for name, rows in protected.items()}
    blocked, answers = defaultdict(set), defaultdict(set)
    for name, rows in splits.items():
        for row, turns in rows:
            for prompt in turns:
                blocked[normalized(prompt)].add(name)
            if row.get("input"):
                blocked[normalized(turns[-1] + "\n" + row["input"])].add(name)
            if normalized(row.get("output")):
                answers[normalized(row["output"])].add(name)

    entries, dpo_prompts, dpo_qa = [], set(), set()
    votes, lengths = defaultdict(list), defaultdict(lambda: {1: [], -1: []})
    length_counts, strategies = Counter(), Counter()
    identical = 0
    for index, item in enumerate(pairs, 1):
        entry = {"index": index, "reasons": []}
        entries.append(entry)
        reasons = entry["reasons"]
        if not isinstance(item, dict):
            reasons.append("invalid_row")
            continue
        strategy = item.get("strategy")
        entry["strategy"] = strategy if isinstance(strategy, str) and strategy in STRATEGIES else "other"
        strategies[entry["strategy"]] += 1
        if item.get("needs_generation", False) is not False:
            reasons.append("unresolved")
        turns = questions(item)
        a, b = item.get("chosen"), item.get("rejected")
        if not turns or not normalized(a) or not normalized(b):
            reasons.append("invalid_fields")
            continue
        dpo_prompts.add(turns[-1])
        dpo_qa.add((turns[-1], a))
        entry["lengths"] = [len(a), len(b)]
        length_counts["shorter" if len(a) < len(b) else "longer" if len(a) > len(b) else "tie"] += 1
        identical += int(a == b)
        left, right = normalized(a), normalized(b)
        if left == right:
            reasons.append("same_response")
        hits = sorted(set().union(*(blocked.get(normalized(turn), set()) for turn in turns)))
        if hits:
            entry["overlap"] = hits
            reasons.append("protected_prompt")
        response_hits = sorted(answers.get(left, set()) | answers.get(right, set()))
        if response_hits:
            entry["response_overlap"] = response_hits
            reasons.append("protected_response")
        if 4 * max(len(a), len(b)) > 5 * min(len(a), len(b)):
            reasons.append("length_ratio")
        key = (tuple(map(normalized, turns)), tuple(sorted((left, right))))
        votes[key].append((entry, left))

    for group in votes.values():
        if len(group) > 1:
            reason = "conflict" if len({vote for _, vote in group}) > 1 else "duplicate"
            for entry, _ in group:
                entry["reasons"].append(reason)

    # Within a generation strategy the same unordered lengths must appear in
    # both directions. An unmatched short-answer preference cannot survive.
    for entry in entries:
        if entry["reasons"]:
            continue
        a, b = entry["lengths"]
        if a != b:
            strategy = pairs[entry["index"] - 1].get("strategy")
            key = (strategy if isinstance(strategy, str) else None, min(a, b), max(a, b))
            lengths[key][1 if a > b else -1].append(entry)
    for directions in lengths.values():
        limit = min(map(len, directions.values()))
        for group in directions.values():
            for entry in group[limit:]:
                entry["reasons"].append("length_unbalanced")

    training = list(_validated_split("train", train)) if train is not None else []
    prompts = {turns[-1] for _, turns in training}
    qa = {(turns[-1], row["output"]) for row, turns in training if row.get("output")}
    all_prompts = prompts | dpo_prompts
    split_stats = {}
    for name, rows in splits.items():
        split_stats[name] = {
            "rows": len(rows),
            "exact_train_prompts": sum(turns[-1] in prompts for _, turns in rows),
            "exact_dpo_prompts": sum(turns[-1] in dpo_prompts for _, turns in rows),
            "exact_either_prompts": sum(turns[-1] in all_prompts for _, turns in rows),
            "exact_train_qa": sum((turns[-1], row.get("output")) in qa for row, turns in rows),
            "exact_chosen_qa": sum((turns[-1], row.get("output")) in dpo_qa for row, turns in rows),
        }
    return {
        "schema": 1, "approved_for_training": False, "pair_count": len(entries),
        "train_rows": len(training), "unique_train_prompts": len(prompts),
        "identical_exact": identical, "strategy_counts": dict(strategies),
        "length_counts": dict(length_counts), "split_stats": split_stats,
        "reason_counts": dict(Counter(reason for e in entries for reason in e["reasons"])),
        "review_indices": [e["index"] for e in entries if not e["reasons"]],
        "rows": entries,
    }


def _load(path):
    text = path.read_text(encoding="utf-8-sig")
    if text.startswith("version https://git-lfs.github.com/spec/v1"):
        raise ValueError(f"{path.name}: Git LFS pointer, actual rows missing")
    return json.loads(text)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pairs", type=Path, default=DEFAULTS["pairs"])
    parser.add_argument("--holdout", type=Path, action="append", default=[],
                        help="Additional protected JSON array, repeatable")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    inputs = dict(DEFAULTS, pairs=args.pairs)
    inputs.update({f"extra_{i}": path for i, path in enumerate(args.holdout, 1)})
    if any(args.output.resolve() == path.resolve() or
           (args.output.exists() and args.output.samefile(path)) for path in inputs.values()):
        raise ValueError("Output must not overwrite an input")
    data = {key: _load(path) for key, path in inputs.items()}
    hashes = {k: hashlib.sha256(json.dumps(v, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
              for k, v in data.items()}
    pairs, train = data.pop("pairs"), data.pop("train")
    report = audit(pairs, data, train)
    report["inputs_sha256"] = hashes
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes((json.dumps(report, sort_keys=True, indent=2) + "\n").encode("utf-8"))


if __name__ == "__main__":
    main()
