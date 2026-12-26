"""CPU-only audit and family-level split for Firefly. See docs/data-audit.md."""
import argparse
from collections import Counter, defaultdict
from functools import lru_cache
from hashlib import sha256
from itertools import combinations
import json
from pathlib import Path
import re
import time
import unicodedata
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
REV = "c4612578d220f165256de094626009a5dcbb0a5c"
SPLITS = ("train", "val", "test")
AUGMENTED = {"template_augmentation", "back_translation", "difficulty_escalation",
             "style_short", "style_gentle", "style_phrase", "adversarial_probe",
             "emotional_depth", "emotional_depth_variant", "casual_chat"}


def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(obj):
    return sha256(canonical(obj).encode()).hexdigest()


def read_rows(path, fetch=False):
    raw = path.read_bytes()
    if raw.startswith(b"version https://git-lfs.github.com/spec/v1"):
        pointer = raw.decode().splitlines()
        if not fetch:
            raise ValueError(f"{path.name} is a Git LFS pointer. Materialize it or use --fetch-v3.")
        size = int(pointer[2].split()[1])
        if not (0 < size <= 16_000_000):
            raise ValueError("Unexpected LFS size")
        url = f"https://media.githubusercontent.com/media/scut-zx/Firefly_LLM_Finetune/{REV}/data/{path.name}"
        for i in range(6):
            try:
                with urlopen(url, timeout=25) as response:
                    raw = response.read(size + 1)
                break
            except OSError:
                if i == 5:
                    raise
                time.sleep(0.5 * (i + 1))
        if len(raw) != size or pointer[1] != "oid sha256:" + sha256(raw).hexdigest():
            raise ValueError(f"LFS digest or size mismatch for {path.name}")
    rows = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(rows, list) or not rows or not all(isinstance(r, dict) for r in rows):
        raise ValueError(f"Expected a non-empty JSON object array in {path}")
    return rows


@lru_cache(maxsize=16384)
def norm(text):
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Missing or empty text field")
    text = unicodedata.normalize("NFKC", text).casefold().strip()
    return "".join(c for c in text if not c.isspace() and
                   not unicodedata.category(c).startswith("P")) or text


def empty_prefix(row):
    """Historical ModelScope import sometimes produced blank leading GPT turns."""
    count = 0
    for t in row.get("conversations", []):
        if t["from"] != "gpt" or t["value"].strip():
            break
        count += 1
    return count


def turns(row):
    if "conversations" not in row:
        yield row["instruction"], row["output"]
        return
    # Use surviving turns only for the historical comparison. Never train on these rows.
    thread = row["conversations"][empty_prefix(row):]
    if not thread or len(thread) % 2:
        raise ValueError("Unpaired conversation")
    for i in range(0, len(thread), 2):
        q, a = thread[i:i + 2]
        if q["from"] != "human" or a["from"] != "gpt":
            raise ValueError("Expected human/gpt alternation")
        yield q["value"], a["value"]


def keys(row):
    """Shared identifiers connect records transitively, including every turn."""
    result = set()
    for q, a in turns(row):
        result.update([("q", norm(q)), ("a", norm(a))])
        if row.get("input"):
            result.add(("q", norm(q + "\n" + row["input"])))
    source = row.get("source", "")
    if source.startswith(("multi_turn:", "multi_turn_thread:")):
        result.add(("thread", source.split(":", 1)[1]))
    if source == "template_augmentation":
        # Recover the fact shared by the three templates in 02b_data_augmentation.py.
        answer = re.sub(r"^(?:嗯……|关于这个……)|(?:。你想了解更多吗？|。这是我知道的。)$",
                        "", row["output"])
        result.add(("template", norm(answer)))
    for field in ("thread_id", "family_id", "parent_id", "id"):
        if row.get(field) is not None:
            result.add(("lineage" if field in {"id", "parent_id"} else field, str(row[field])))
    return result


def all_keys(rows):
    return set().union(*(keys(r) for r in rows))


def components(rows):
    parent = list(range(len(rows)))
    seen = {}

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, row in enumerate(rows):
        for key in keys(row):
            parent[find(i)] = find(seen.setdefault(key, i))
    groups = defaultdict(list)
    for i, row in enumerate(rows):
        groups[find(i)].append(row)
    return [sorted(g, key=canonical) for g in groups.values()]


def dpo_keys(row):
    prompts = re.findall(r"<\|im_start\|>user\s*(.*?)<\|im_end\|>", row["prompt"], re.S)
    if not prompts:
        raise ValueError("Expected a ChatML user message in DPO prompt")
    return {("q", norm(q)) for q in prompts} | {("a", norm(row[k])) for k in ("chosen", "rejected")}


def eligible_dpo(pairs, forbidden):
    return [p for p in pairs if not p.get("needs_generation")
            and norm(p["chosen"]) != norm(p["rejected"]) and not dpo_keys(p) & forbidden]


def export_row(row):
    # train_firefly_lora.load_training_data ignores Alpaca input.
    if row.get("input"):
        return dict(row, instruction=row["instruction"] + "\n" + row["input"], input="")
    return row


def partition(rows, probes, pairs, seed):
    reserved = {("q", norm(p["prompt"])) for p in probes}
    forbidden = set(reserved)
    result = {s: [] for s in SPLITS}
    dropped = Counter()
    valid = [r for r in rows if not empty_prefix(r)]
    dropped["empty_gpt_prefix"] = len(rows) - len(valid)
    groups = components(valid)
    # Greedy deficit by category, counting only the unaugmented rows.
    counts = defaultdict(Counter)
    for group in sorted(groups, key=lambda g: (-len(g), digest([seed, g]))):
        family = all_keys(group)
        if family & reserved:
            dropped["probe_family"] += len(group)
            forbidden.update(family)
            continue
        base = [r for r in group if r.get("source") not in AUGMENTED]
        split = "train"
        if base:
            category = Counter(r.get("category", "") for r in base).most_common(1)[0][0]
            count = counts[category]
            # Place whole groups even when an exact 80/10/10 split is impossible.
            fractions = {"train": 0.8, "val": 0.1, "test": 0.1}
            target = sum(count.values()) + len(base)
            split = max(SPLITS, key=lambda s: target * fractions[s] - count[s])
            count[split] += len(base)
        if split != "train":
            forbidden.update(family)
            dropped["heldout_augmentation"] += len(group) - len(base)
            group = base
        result[split].extend(group)
    if not all(result.values()):
        raise ValueError("Too few independent families for three nonempty splits")
    for x, y in combinations(SPLITS, 2):
        if all_keys(result[x]) & all_keys(result[y]):
            raise ValueError(f"Unexpected overlap between {x} and {y}")
    return result, eligible_dpo(pairs, forbidden), {
        "groups": len(groups), "largest_group": max(map(len, groups)), "excluded": dict(dropped)
    }


def compare(left, right):
    common = all_keys(left) & all_keys(right)
    raw = set(t for r in left for t in turns(r))
    questions, answers = map(set, zip(*raw))
    return {
        "right_rows_exact_question": sum(any(q in questions for q, _ in turns(r)) for r in right),
        "right_rows_exact_answer": sum(any(a in answers for _, a in turns(r)) for r in right),
        "right_rows_exact_pair": sum(any(t in raw for t in turns(r)) for r in right),
        "right_rows_any_shared_key": sum(bool(keys(r) & common) for r in right),
        "shared_key_counts": dict(Counter(kind for kind, _ in common)),
    }


def describe(parts, probes, pairs):
    sft = all_keys(parts["train"])
    pref = set().union(*(dpo_keys(p) for p in pairs))
    return {
        "counts": {k: len(v) for k, v in parts.items()},
        "multi_turn_rows": {k: sum("conversations" in r for r in v) for k, v in parts.items()},
        "rows_with_empty_gpt_prefix": {k: sum(bool(empty_prefix(r)) for r in v) for k, v in parts.items()},
        "rows_nonempty_input": {k: sum(bool(r.get("input")) for r in v) for k, v in parts.items()},
        "split_overlap": {f"{x}_vs_{y}": compare(parts[x], parts[y]) for x, y in combinations(SPLITS, 2)},
        "dpo_rows": len(pairs),
        "dpo_strategy": dict(Counter(r["strategy"] for r in pairs)),
        "dpo_identical_raw": sum(p["chosen"] == p["rejected"] for p in pairs),
        "dpo_identical_normalized": sum(norm(p["chosen"]) == norm(p["rejected"]) for p in pairs),
        "heldout_rows_matching_dpo": {s: sum(bool(keys(r) & pref) for r in parts[s]) for s in ("val", "test")},
        "probe_rows": len(probes),
        "probe_hits_in_sft": sum(("q", norm(p["prompt"])) in sft for p in probes),
        "probe_hits_in_sft_or_dpo": sum(("q", norm(p["prompt"])) in (sft | pref) for p in probes),
    }


def audit(version, seed, fetch):
    data = ROOT / "data"
    suffix = "_v3" if version == "v3" else ""
    old = {s: read_rows(data / f"firefly_{s}{suffix}.json", fetch) for s in SPLITS}
    pool = read_rows(data / f"firefly_training_{version}.json", fetch)
    pairs = read_rows(data / "dpo_preference_pairs_ready.json")
    probes = read_rows(ROOT / "evaluation" / "test_cases.json")
    missing = Counter(canonical(r) for part in old.values() for r in part) - Counter(map(canonical, pool))
    if missing:
        raise ValueError("Original rows not in the pool. Check dataset versions.")
    parts, filtered, grouping = partition(pool, probes, pairs, seed)
    outputs = {f"firefly_{s}.json": [export_row(r) for r in part] for s, part in parts.items()}
    outputs["dpo_preference_pairs_ready.json"] = filtered
    return {
        "pool_rows": len(pool),
        "pool_nonempty_input": sum(bool(r.get("input")) for r in pool),
        "pool_sources": dict(Counter(r.get("source", "original").split(":")[0] for r in pool)),
        "original_rows_covered_by_pool": sum(map(len, old.values())),
        "input_sha256": {name: digest(rows) for name, rows in dict(old, pool=pool, dpo=pairs, probes=probes).items()},
        "historical": describe(old, probes, pairs),
        "grouping": grouping,
        "proposed": describe({s: outputs[f"firefly_{s}.json"] for s in SPLITS}, probes, filtered),
        "output_sha256": {name: digest(rows) for name, rows in outputs.items()},
    }, outputs


def write_new(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as out:
        json.dump(obj, out, ensure_ascii=False, indent=2, sort_keys=True)
        out.write("\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", choices=["v2", "v3", "both"], default="v2")
    parser.add_argument("--fetch-v3", action="store_true", help="Resolve v3 LFS pointers in memory from pinned GitHub revision")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--report", type=Path, help="New file. Defaults to stdout")
    parser.add_argument("--output", type=Path, help="New directory for versioned training files")
    args = parser.parse_args()
    if any(p and p.exists() for p in (args.report, args.output)):
        parser.error("Choose new paths. Existing files or directories will not be overwritten.")
    versions = ["v2", "v3"] if args.version == "both" else [args.version]
    try:
        audits = {v: audit(v, args.seed, args.fetch_v3 and v == "v3") for v in versions}
    except (ValueError, OSError, KeyError) as exc:
        parser.error(str(exc))
    report = {"seed": args.seed, "lfs_revision": REV, **{v: audits[v][0] for v in versions}}
    if args.output:
        for v, (_, files) in audits.items():
            for name, rows in files.items():
                write_new(args.output / v / name, rows)
    if args.report:
        write_new(args.report, report)
    else:
        print(json.dumps(report, ensure_ascii=True, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
