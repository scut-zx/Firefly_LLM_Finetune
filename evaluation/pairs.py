"""Frozen contrast pairs. Pass just one utterance to each stateless prediction."""
import argparse
import hashlib
import json
from collections import Counter
from math import comb
from pathlib import Path

from firefly import intent, routing

ROOT = Path(__file__).resolve().parents[1]
FILE = ROOT / "evaluation/frozen_pairs.json"
REPORT = ROOT / "reports/pairs.json"
KEYS = ("scene", "override", "suppress")
MODES = {
    "rules": lambda text: routing.parse(text, "rules"),
    "knn": lambda text: routing.parse(text, "knn"),
    "hybrid": routing.parse,
    "scope_only": lambda text: routing.parse(intent.own_text(text)),
    "clause": intent.parse,
}


def fingerprint(path):
    return hashlib.sha256(Path(path).read_text(encoding="utf8").encode()).hexdigest()


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def split():
    if fingerprint(FILE) != "879ecc51a101c780cc5300f7d142b9794d57af0af5ec5d37f432d361fc4deb09":
        raise ValueError("Frozen labels changed. Create a new evaluation version.")
    pairs = read(FILE)
    dev = read(ROOT / "evaluation/companion_cases.json")
    training = [s for group in read(routing.SEED).values() for s in group]
    known = set(map(routing.normalize, training + [x["text"] for x in dev]))
    texts = [routing.normalize(q[k]["text"]) for q in pairs for k in ("a", "b")]
    if (len(set(texts)) != len(texts) or not all(texts) or
            len(set(q["id"] for q in pairs)) != len(pairs)):
        raise ValueError("Duplicate case or text")
    for pair in pairs:
        if all(pair["a"][key] == pair["b"][key] for key in KEYS):
            raise ValueError("No contrast")
    return pairs, dev, len(set(texts) & known)


def predict(text):
    return {name: {k: parsed[k] for k in KEYS} for name, fn in MODES.items()
            for parsed in [fn(text)]}


def assess(item):
    return dict(text=item["text"], expected={k: item[k] for k in KEYS},
                predictions=predict(item["text"]))


def correct(item, mode):
    return item["expected"] == item["predictions"][mode]


def score(rows, mode):
    hits = Counter(k for row in rows for k in KEYS
                   if row["expected"][k] == row["predictions"][mode][k])
    scenes = {s: [r for r in rows if r["expected"]["scene"] == s] for s in routing.SCENES}
    strata = {k: dict(joint=sum(correct(r, mode) for r in group), n=len(group))
              for k, group in scenes.items()}
    must = [r for r in rows if r["expected"]["suppress"]]
    may = [r for r in rows if not r["expected"]["suppress"]]
    return dict(n=len(rows), joint=sum(correct(row, mode) for row in rows),
                fields=dict(hits), by_scene=strata,
                missed=sum(not r["predictions"][mode]["suppress"] for r in must), must=len(must),
                unnecessary=sum(r["predictions"][mode]["suppress"] for r in may), may=len(may))


def pair_hit(pair, mode):
    return all(correct(pair[k], mode) for k in ("a", "b"))


def compare(pairs, old, new):
    fixed, broken = [], []
    for pair in pairs:
        if pair_hit(pair, old) != pair_hit(pair, new):
            (fixed if pair_hit(pair, new) else broken).append(pair["id"])
    # Descriptive only. Synthetic cases share templates within groups.
    n = len(fixed) + len(broken)
    tail = sum(comb(n, k) for k in range(min(len(fixed), len(broken)) + 1))
    return dict(fixed=fixed, broken=broken,
                paired_exact_p=round(min(1, 2 * tail / 2**n), 7))


def run():
    pairs, dev, overlap = split()
    records = [dict(id=p["id"], group=p["group"], a=assess(p["a"]), b=assess(p["b"])) for p in pairs]
    rows = [p[k] for p in records for k in ("a", "b")]
    development = [assess(item) for item in dev]
    methods = {}
    for mode in MODES:
        groups = {}
        for group in sorted({p["group"] for p in records}):
            subset = [p for p in records if p["group"] == group]
            groups[group] = dict(hits=sum(pair_hit(p, mode) for p in subset), n=len(subset))
        methods[mode] = dict(pairs=sum(pair_hit(p, mode) for p in records), groups=groups,
                             singles=score(rows, mode), development=score(development, mode))
    return dict(scope="Synthetic contrast pairs. No model, user traffic or learned profile.",
                pair_count=len(pairs), overlap_with_dev_or_seed=overlap,
                files={p.name: fingerprint(p) for p in [FILE, Path(intent.__file__), Path(routing.__file__),
                                                       routing.SEED, ROOT / "evaluation/companion_cases.json"]},
                methods=methods, transitions={key: compare(records, key, "clause")
                                              for key in MODES if key != "clause"}, cases=records)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=REPORT)
    result = run()
    output = parser.parse_args().output
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    for key, data in result["methods"].items():
        print(key, data["pairs"], data["singles"], "development", data["development"]["joint"])
    print("paired", result["transitions"]["hybrid"], "normalized overlap", result["overlap_with_dev_or_seed"])
