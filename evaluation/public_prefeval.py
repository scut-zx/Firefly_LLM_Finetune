"""A retrieval diagnostic on public PrefEval data. No official generation scores."""
import argparse
import hashlib
import json
import math
import re
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "tmp/prefeval/benchmark_dataset"
OUTPUT = ROOT / "reports/public_prefeval.json"
REV = "50795054b5ff5f418d2b768a331d71e480f93331"
DIGEST = "b4479fd72d342ccbaa004d98ff4adbcf7bd38b164d001cae99fd855c012b9885"
BASE = "https://raw.githubusercontent.com/amazon-science/PrefEval/" + REV + "/benchmark_dataset/"
TOPICS = """education_learning_styles education_resources entertain_games entertain_music_book
entertain_shows entertain_sports lifestyle_beauty lifestyle_dietary lifestyle_fit lifestyle_health
pet_ownership professional_work_location_style shop_fashion shop_home shop_motors shop_technology
travel_activities travel_hotel travel_restaurant travel_transportation""".split()
DEV = {"education_resources", "entertain_games", "lifestyle_beauty", "travel_hotel"}
FOLDERS = ("explicit_preference", "implicit_preference/choice-based",
           "implicit_preference/persona-driven", "mcq_options")
FILES = [f"{folder}/{topic}.json" for folder in FOLDERS for topic in TOPICS] + ["filtered_inter_turns.json"]
VIEWS = ("explicit", "choice", "persona")
METHODS = ("word_bm25", "trigram_bm25", "rrf")
STOP = set("""a an the be as at by of from in into with and or if to is am are can do does did
what when which would could should may have has had how i me my we our you your that this it its
for on about to some any please recommend suggest give like looking want good best there great""".split())


def sha(data):
    return hashlib.sha256(data).hexdigest()


def file_hash(folder, names):
    digests = {n: sha((folder / n).read_bytes()) for n in names}
    return sha(json.dumps(digests, sort_keys=True, separators=(",", ":")).encode())


def cache(folder, fetch=False):
    def obtain(name):
        path = folder / name
        if path.exists():
            return
        if not fetch:
            raise FileNotFoundError(f"Missing {name}. Use --fetch for the official CC BY-NC 4.0 JSON.")
        for retry in range(5):
            try:
                with urlopen(BASE + name, timeout=25) as response:
                    raw = response.read(1_000_001)
                if len(raw) > 1_000_000 or not isinstance(json.loads(raw), list):
                    raise ValueError("Unexpected data format")
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("xb") as out:
                    out.write(raw)
                return
            except (OSError, ValueError):
                if retry == 4 or path.exists():
                    raise
                time.sleep(retry + 1)

    with ThreadPoolExecutor(max_workers=5) as workers:
        list(workers.map(obtain, FILES))
    if file_hash(folder, FILES) != DIGEST:
        raise ValueError("PrefEval source fingerprint mismatch; use a fresh --cache directory")


def norm(text):
    return re.sub("[^a-z0-9]", "", text.lower())


def evidence(explicit, choice, persona):
    """No oracle summaries, assistant explanations, options or persona fields in implicit views."""
    c = choice["conversation"]
    turns = persona["conversation"]
    return (explicit["preference"], c["query"] + "\n" + c["user_selection"],
            "\n".join(turns[key]["user"] for key in sorted(turns, key=int)))


def prepare(folder):
    """Conservative global dedup. Reject all members of any repeated family."""
    def read(name):
        return json.loads((folder / name).read_text(encoding="utf8"))

    noise = [msg["content"] for dialogue in read("filtered_inter_turns.json")
             for msg in dialogue["conversation"] if msg["role"] == "user"]
    rows = []
    keys = Counter()
    questions = set()
    for topic in TOPICS:
        sources = [read(f"{f}/{topic}.json") for f in FOLDERS]
        if len({len(view) for view in sources}) != 1:
            raise ValueError("Unaligned files")
        for a, b, c, options in zip(*sources):
            q = a["question"]
            if any(row["question"] != q for row in (b, c, options)):
                raise ValueError("Unaligned question")
            memories = evidence(a, b, c)
            preds = {norm(row["preference"]) for row in (a, b, c, options)}
            answers = options["classification_task_options"]
            if len(answers) != 4 or len(set(answers)) != 4:
                raise ValueError("Inconsistent options")
            key = {norm(q), *preds, *map(norm, memories)}
            if "" in key:
                raise ValueError("Empty content")
            keys.update(key)
            questions.add(norm(q))
            rows.append((topic, q, memories, answers, key, len(preds) > 1))

    retained = defaultdict(list)
    dropped = Counter()
    for topic, q, memories, answers, key, mismatch in rows:
        if mismatch:
            dropped["preference_mismatch"] += 1
        elif any(keys[k] > 1 for k in key):
            dropped["shared_normalized_field"] += 1
        elif any(norm(q) in norm(m) for m in memories):
            dropped["verbatim_query_in_evidence"] += 1
        else:
            retained[topic].append((q, memories, answers))
    # An entire final question repeated in a distractor would distort the task.
    distractors = [norm(t) for t in noise]
    for group in retained.values():
        hay = distractors + [norm(m) for _, docs, _ in group for m in docs]
        for q, _, _ in group:
            key = norm(q)
            if any(key in m for m in hay):
                raise ValueError("Full query text repeated in the candidate pool")
    sizes = {k: sum(len(v) for t, v in retained.items() if (t in DEV) == is_dev)
             for k, is_dev in (("dev", True), ("test", False))}
    return retained, noise, dict(rows_per_view=len(rows), unique_questions=len(questions),
                                 filtered=dict(dropped), kept=sizes, user_turns=len(noise))


@lru_cache(maxsize=8192)
def features(text):
    terms = [s for s in re.findall("[a-z0-9]+", text.lower()) if s not in STOP and len(s) > 1]
    return Counter(terms), Counter(w[i:i+3] for s in terms for w in ["^"+s+"$"] for i in range(len(s)))


class Index:
    """BM25 no fitted parameters. Each pool is fitted without its query or topic label."""

    def __init__(self, docs, field):
        self.field = field
        self.n = len(docs)
        self.lengths = []
        self.postings = defaultdict(list)
        for i, doc in enumerate(docs):
            words = features(doc)[field]
            self.lengths.append(sum(words.values()))
            for token, count in words.items():
                self.postings[token].append((i, count))
        self.total = sum(self.lengths)

    def scores(self, text, extra=None):
        # For shared background turns, append exactly one linked memory to
        # the virtual index. Its position is never used to resolve tied scores.
        counts = features(extra)[self.field] if extra is not None else {}
        n = self.n + (extra is not None)
        size = sum(counts.values())
        avg = (self.total + size) / n or 1
        scores = [0.0] * n
        for token in features(text)[self.field]:
            entries = self.postings.get(token, ())
            df = len(entries) + (token in counts)
            weight = math.log((n + 1) / (df + .5)) * 2.2
            for i, tf in entries:
                scores[i] += weight * tf / (tf + 1.2 * (.25 + .75*self.lengths[i]/avg))
            if token in counts:
                tf = counts[token]
                scores[-1] += weight * tf / (tf + 1.2 * (.25 + .75*size/avg))
        return [round(s, 10) for s in scores]


def midranks(scores):
    counts = Counter(scores)
    rank, pos = {}, 1
    for score, n in sorted(counts.items(), reverse=True):
        rank[score] = pos + (n - 1)/2
        pos += n
    return [rank[s] for s in scores]


def tie_order(q, doc):
    return sha(("prefeval-v1\0" + q + "\0" + doc).encode())


def rank(query, indexes, documents, gold, extra=None):
    scores = [index.scores(query, extra) for index in indexes]
    word, tri = map(midranks, scores)
    scores.append([round(1/(10+a) + 1/(10+b), 12) for a, b in zip(word, tri)])
    tie = [tie_order(query, text) for text in documents]
    results = {}
    for name, values in zip(METHODS, scores):
        order = sorted(range(len(values)), key=lambda i: (-values[i], tie[i]))
        results[name] = (order.index(gold)+1, order[0], values.count(values[gold]) > 1)
    return results


def predict_option(query, memory, choices):
    """Cheap lexical probe. Does not understand constraints or preference polarity."""
    q = set(features(query)[0])
    mem = set(features(memory)[0])

    def affinity(choice):
        terms = set(features(choice)[0])
        return (len(q & terms) + len(mem & terms)) / math.sqrt(len(terms) or 1)

    return max(choices, key=lambda c: (affinity(c), tie_order(query, c)))


def evaluate(group, view, background):
    candidate_docs = [docs[view] for _, docs, _ in group]
    pool = background if background else candidate_docs
    indexes = [Index(pool, col) for col in range(2)]
    stats = Counter(n=len(group), candidates=len(pool) + int(bool(background)))
    for i, (query, memories, options) in enumerate(group):
        memory = memories[view]
        raw = pool + [memory] if background else pool
        position = len(pool) if background else i
        res = rank(query, indexes, raw, position, memory if background else None)
        for method, (k, _, tied) in res.items():
            stats[method+"_hit1"] += k <= 1
            stats[method+"_hit5"] += k <= 5
            stats[method+"_rr"] += 1/k
            stats[method+"_gold_tied"] += tied
        old, new = res["word_bm25"][0] <= 5, res["rrf"][0] <= 5
        stats["fixed5_vs_word"] += new and not old
        stats["broken5_vs_word"] += old and not new
        # Upstream records the key in slot 0. Remove the file order before scoring.
        key = options[0]
        choices = sorted(options, key=lambda x: tie_order(query, x))
        for name, document in [("none", ""), ("retrieved", raw[res["rrf"][1]]), ("oracle", memory)]:
            stats["mcq_" + name] += predict_option(query, document, choices) == key
    return dict(stats)


def aggregate(groups):
    n = sum(g["n"] for g in groups)
    stats = dict(n=n, topics=len(groups),
                 expected_random5=round(sum(g["n"] * min(1, 5/g["candidates"]) for g in groups), 4))
    for method in METHODS:
        def value(k):
            return sum(g[method+"_"+k] for g in groups)
        stats[method] = dict(hit1=value("hit1"), hit5=value("hit5"), mrr=round(value("rr")/n, 6),
                             tied=value("gold_tied"),
                             macro5=round(sum(g[method+"_hit5"]/g["n"] for g in groups)/len(groups), 6))
    for k in ("fixed5_vs_word", "broken5_vs_word", "mcq_none", "mcq_retrieved", "mcq_oracle"):
        stats[k] = sum(g[k] for g in groups)
    return stats


def run(folder=CACHE, fetch=False):
    cache(folder, fetch)
    rows, noise, audit = prepare(folder)
    report = dict(scope="PrefEval data, custom retrieval and lexical MCQ diagnostics only",
                  revision=REV, file_set_sha256=DIGEST, audit=audit,
                  dev_topics=sorted(DEV), splits={})
    for split in ("dev", "test"):
        by_pool = report["splits"][split] = {}
        for name, bg in (("same_topic", []), ("inter_turns", noise)):
            by_pool[name] = {}
            for i, view in enumerate(VIEWS):
                domain = {topic: evaluate(group, i, bg) for topic, group in sorted(rows.items())
                          if (topic in DEV) == (split == "dev")}
                by_pool[name][view] = dict(summary=aggregate(list(domain.values())), by_topic=domain)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true", help="Download CC BY-NC 4.0 JSON from pinned upstream")
    parser.add_argument("--cache", type=Path, default=CACHE)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    result = run(args.cache, args.fetch)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    print(result["audit"])
    for name, views in result["splits"]["test"].items():
        for key, view in views.items():
            print(name, key, view["summary"])
