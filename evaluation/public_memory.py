"""CPU session retrieval on the immutable LongMemEval-S cleaned snapshot.

No model calls, generated answers, official leaderboard scores or private journals.
Only user/assistant text and timestamps cross the ranking boundary. All references
to gold markers and session IDs remain in the evaluation layer.
"""
import argparse
import hashlib
import json
import math
import random
import re
import tempfile
import urllib.request
from collections import Counter
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
REVISION = "98d7416c24c778c2fee6e6f3006e7a073259d48f"
FILENAME = "longmemeval_s_cleaned.json"
URL = ("https://huggingface.co/datasets/xiaowu0162/longmemeval-cleaned/resolve/"
       + REVISION + "/" + FILENAME)
EXPECTED_SHA = "d6f21ea9d60a0d56f34a05b609c79c88a451d2ae03597821ea3d5a9678c3a442"
EXPECTED_SIZE = 277383467
LOCAL = ROOT / "tmp" / "longmemory" / FILENAME
REPORT = ROOT / "reports" / "public_memory.json"
REFERENCE = "9e0b455f4ef0e2ab8f2e582289761153549043fc"
K1, B, RRF, DRAWS, SEED = 1.2, 0.75, 10, 3000, 3181
METHODS = ("recent", "session_bm25", "peak_turn", "fusion")
WORD = re.compile("[a-z0-9]+")
STOP = frozenset(("a an and are as at be by did do does for from had has have i in is it "
                  "my of on or that the this to was were what which who with you your").split())


def verify(path):
    h = hashlib.sha256()
    with path.open("rb") as inp:
        for block in iter(lambda: inp.read(2**20), b""):
            h.update(block)
    if path.stat().st_size != EXPECTED_SIZE or h.hexdigest() != EXPECTED_SHA:
        raise ValueError("Expected the pinned LongMemEval-S cleaned snapshot. Check size and SHA-256.")


def fetch():
    """Only the pinned public data URL. Never download into a tracked directory."""
    if LOCAL.exists():
        verify(LOCAL)
        return
    LOCAL.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=LOCAL.parent) as folder:
        pending = Path(folder) / FILENAME
        with urllib.request.urlopen(URL, timeout=90) as source, pending.open("xb") as dest:
            size = 0
            for chunk in iter(lambda: source.read(2**20), b""):
                size += len(chunk)
                if size > EXPECTED_SIZE:
                    raise ValueError("File is larger than the pinned snapshot")
                dest.write(chunk)
        verify(pending)
        pending.rename(LOCAL)


def records(path):
    # Decode a single conversation history at a time. Only this release's
    # verified pretty-printed array is supported, not arbitrary JSON layouts.
    with path.open(encoding="utf8") as src:
        block = []
        for line in src:
            if line.startswith("    {"):
                block = [line]
            elif line.startswith("    }"):
                yield json.loads("".join(block) + "}")
                block = []
            elif block:
                block.append(line)
        if block:
            raise ValueError("Truncated dataset record")


def tokens(text):
    return [t for t in WORD.findall(text.lower()) if t not in STOP]


def bm25(query, documents):
    """Score within one question's history only, without a fitted corpus."""
    length = [sum(doc.values()) for doc in documents]
    avg = sum(length) / len(length) or 1.0
    scores = [0.0] * len(documents)
    for term in sorted(set(query)):
        tf = [doc.get(term, 0) for doc in documents]
        df = sum(x > 0 for x in tf)
        if df:
            idf = math.log1p((len(tf) - df + 0.5) / (df + 0.5))
            for i, count in enumerate(tf):
                if count:
                    norm = K1 * (1 - B + B * length[i] / avg)
                    scores[i] += idf * count * (K1 + 1) / (count + norm)
    return scores


def rank(question, sessions, timestamps):
    """Sessions contain *only* lists of strings. Return positions, never IDs."""
    if len(sessions) != len(timestamps) or not sessions:
        raise ValueError("Each session needs a timestamp")
    recent = sorted(range(len(sessions)), key=timestamps.__getitem__, reverse=True)
    query = tokens(question)
    merged, turns, owners = [], [], []
    for j, session in enumerate(sessions):
        bag = Counter()
        for text in session:
            terms = Counter(tokens(text))
            turns.append(terms)
            owners.append(j)
            bag.update(terms)
        merged.append(bag)
    peak = [0.0] * len(sessions)
    if turns:
        for j, score in zip(owners, bm25(query, turns)):
            peak[j] = max(peak[j], score)
    whole = bm25(query, merged)
    by_session = sorted(recent, key=whole.__getitem__, reverse=True)
    by_turn = sorted(recent, key=peak.__getitem__, reverse=True)
    fused = [0.0] * len(sessions)
    for order in (by_session, by_turn):
        for k, index in enumerate(order, 1):
            fused[index] += 1 / (RRF + k)
    return dict(recent=recent, session_bm25=by_session, peak_turn=by_turn,
                fusion=sorted(recent, key=fused.__getitem__, reverse=True))


def project(row, user_only):
    allowed = {"user"} if user_only else {"user", "assistant"}
    sessions = [[t["content"] for t in s if t["role"] in allowed]
                for s in row["haystack_sessions"]]
    return row["question"], sessions, row["haystack_dates"]


def targets(row, user_only):
    """Gold session positions. Only consulted by the evaluator."""
    ids, sessions = row["haystack_session_ids"], row["haystack_sessions"]
    if len(ids) != len(sessions):
        raise ValueError("Session labels do not align")
    if user_only:
        gold = {i for i, (sid, turns) in enumerate(zip(ids, sessions))
                if "answer" in sid and any(t.get("has_answer") for t in turns if t["role"] == "user")}
    else:
        gold_ids = set(row["answer_session_ids"])
        gold = {i for i, sid in enumerate(ids) if sid in gold_ids}
        if not gold_ids or len(gold) != len(gold_ids) or not gold_ids.issubset(ids):
            raise ValueError("Missing or ambiguous session-level evidence")
    if len({ids[i] for i in gold}) != len(gold):
        raise ValueError("Duplicate evidence ID")
    return gold


def measure(order, gold):
    if not gold:
        raise ValueError("Retrieval without targets is undefined")
    out = {}
    for k in (5, 10):
        found = [i for i, j in enumerate(order[:k], 1) if j in gold]
        out[f"all@{k}"] = int(len(found) == len(gold))
        out[f"any@{k}"] = int(bool(found))
        out[f"coverage@{k}"] = len(found) / len(gold)
        # The reference code weights ranks 1 and 2 equally.
        def dcg(ranks):
            return sum(1 / math.log2(max(2, rank_no)) for rank_no in ranks)
        out[f"lme_ndcg@{k}"] = dcg(found) / dcg(range(1, min(len(gold), k) + 1))
    return out


def summarize(rows):
    count = len(rows)
    if not count:
        return {"n": 0}
    result = {"n": count, "methods": {}}
    for method in METHODS:
        total = Counter()
        for row in rows:
            total.update(row["metrics"][method])
        result["methods"][method] = {k: round(v / count, 6) for k, v in total.items()}
        result["methods"][method]["all@5_hits"] = total["all@5"]
    for alternative in ("peak_turn", "fusion"):
        pairs = [(row["metrics"]["session_bm25"]["all@5"], row["metrics"][alternative]["all@5"])
                 for row in rows]
        result[f"{alternative}_vs_session@5"] = {
            "fixed": pairs.count((0, 1)), "broken": pairs.count((1, 0)),
            "both": pairs.count((1, 1)), "neither": pairs.count((0, 0)),
        }
    return result


def clusters(rows):
    """Keep questions linked by any shared evidence session in one resampling unit."""
    parent = list(range(len(rows)))

    def root(i):
        while i != parent[i]:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    seen = {}
    for i, row in enumerate(rows):
        for sid in sorted(row["gold_ids"]):
            parent[root(i)] = root(seen.setdefault(sid, i))
    groups = {}
    for i, row in enumerate(rows):
        groups.setdefault(root(i), []).append(row)
    return list(groups.values())


def paired_interval(rows):
    # Percentile cluster bootstrap, descriptive on a fixed synthetic benchmark.
    blocks = clusters(rows)
    counts = [(sum(r["metrics"]["fusion"]["all@5"] - r["metrics"]["session_bm25"]["all@5"]
                   for r in block), len(block)) for block in blocks]
    if len(counts) < 10 or not any(d for d, _ in counts):
        # Empirical bootstrap on an unchanged sample cannot quantify unseen
        # regressions. Do not turn it into an apparently certain [0, 0].
        return {"clusters": len(blocks), "max_cluster": max(map(len, blocks)),
                "draws": 0, "seed": SEED,
                "delta": round(sum(d for d, _ in counts) / len(rows), 6), "ci95": None}
    rng = random.Random(SEED)
    deltas = []
    for _ in range(DRAWS):
        hits, n = 0, 0
        for _ in counts:
            d, k = rng.choice(counts)
            hits, n = hits + d, n + k
        deltas.append(hits / n)
    deltas.sort()
    return {"clusters": len(blocks), "max_cluster": max(map(len, blocks)),
            "draws": DRAWS, "seed": SEED,
            "delta": round(sum(d for d, _ in counts) / len(rows), 6),
            "ci95": [round(deltas[int(q * (DRAWS - 1))], 6) for q in (0.025, 0.975)]}


def aggregate(rows):
    def slice_metrics(group):
        return dict(summarize(group), fusion_vs_session_all5=paired_interval(group))

    return dict(overall=summarize(rows), fusion_vs_session_all5=paired_interval(rows),
                candidates=sum(r["sessions"] for r in rows),
                all5_feasible=sum(len(r["gold_ids"]) <= 5 for r in rows),
                by_type={t: slice_metrics([r for r in rows if r["type"] == t])
                         for t in sorted({r["type"] for r in rows})},
                by_supports={str(n): slice_metrics([r for r in rows if len(r["gold_ids"]) == n])
                             for n in sorted({len(r["gold_ids"]) for r in rows})})


def evaluate(path):
    verify(path)
    history, official, qids = [], [], set()
    audit = Counter()
    for record in records(path):
        qid = record["question_id"]
        if qid in qids:
            raise ValueError("Duplicate question")
        qids.add(qid)
        if "_abs" in qid:
            audit["abstention_excluded"] += 1
            continue
        ids = record["haystack_session_ids"]
        dates = record["haystack_dates"]
        audit["session_candidates"] += len(ids)
        audit["source_turns"] += sum(map(len, record["haystack_sessions"]))
        audit["nonmonotone_date_rows"] += int(dates != sorted(dates))
        audit["later_than_query_rows"] += int(max(dates) > record["question_date"])
        audit["duplicate_id_rows"] += int(len(ids) != len(set(ids)))
        full_gold = targets(record, False)
        for user_only, results in ((False, history), (True, official)):
            gold = targets(record, user_only)
            if not gold:
                audit["no_user_evidence_excluded"] += 1
                continue
            if user_only and gold != full_gold:
                audit["different_user_evidence_rows"] += 1
            orders = rank(*project(record, user_only))
            results.append({"metrics": {m: measure(order, gold) for m, order in orders.items()},
                            "sessions": len(ids), "type": record["question_type"],
                            "gold_ids": {ids[i] for i in gold}})
    if (len(qids), len(history), len(official)) != (500, 470, 419):
        raise ValueError("Unexpected question counts")
    return dict(scope="LongMemEval-S cleaned. Independent session retrieval, not QA or a deployed model.",
                source=dict(url=URL, bytes=EXPECTED_SIZE, sha256=EXPECTED_SHA, questions=len(qids),
                            reference_commit=REFERENCE),
                settings=dict(k1=K1, b=B, fusion_rrf=RRF, cutoffs=[5, 10],
                              ties="newer session, then original position"),
                audit=dict(audit), full_dialogue=aggregate(history), user_only=aggregate(official))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true", help="Fetch fixed public snapshot into ignored tmp/")
    parser.add_argument("--output", type=Path, default=REPORT)
    parser.add_argument("--data", type=Path, default=LOCAL)
    args = parser.parse_args()
    if args.fetch:
        if args.data != LOCAL:
            parser.error("--fetch only supports the default local path")
        fetch()
    if not args.data.is_file():
        parser.error("Data missing. Use --fetch or supply the pinned file with --data.")
    result = evaluate(args.data)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    for key in ("full_dialogue", "user_only"):
        print(key, result[key]["overall"]["n"], result[key]["fusion_vs_session_all5"])


if __name__ == "__main__":
    main()
