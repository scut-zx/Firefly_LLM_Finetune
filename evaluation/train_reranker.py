"""Fit and audit an eight-parameter same-topic memory reranker. CPU and offline only."""
import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from evaluation import dense_preference as encoder
from evaluation import public_prefeval as corpus
from firefly import rerank

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "reports/reranker.json"
WEIGHTS = ROOT / "reports/reranker_weights.json"
PENALTIES = (0.01, 0.1, 1.)
BASELINES = ("word", "trigram", "dense", "fusion", "centered", "equal")
MODEL_SHA = "eaa086f0ffee582aeb45b36e34cdd1fe2d6de2bef61f8a559a1bbc9bd955917b"


def checksum(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def records(group, view, vectors):
    """The index sees unordered candidate evidence, not question IDs or option labels."""
    import numpy as np
    pool = sorted(m[view] for _, m, _ in group)
    if len(set(pool)) != len(group):
        raise ValueError("Duplicate positive documents")
    indexes = [corpus.Index(pool, col) for col in range(2)]
    base = np.stack([vectors[d] for d in pool])
    for query, memories, _ in group:
        word, tri = [index.scores(query) for index in indexes]
        raw = rerank.columns(query, pool, vectors, word, tri)
        x = rerank.matrix(raw)
        dense = [round(score, 6) for score in (base*vectors[query]).sum(axis=1).tolist()]
        combined = [1/(10+w) + 1/(10+v) for w, v in zip(corpus.midranks(word), corpus.midranks(dense))]
        baseline = dict(word=word, trigram=tri, dense=dense, fusion=combined,
                        centered=raw["centered"], equal=rerank.scores(x, dict.fromkeys(rerank.FEATURES, 1.)))
        ties = [corpus.tie_order(query, d) for d in pool]
        yield x, ties, baseline, pool.index(memories[view])


def encode_split(rows, split, model_dir):
    topics = {t: g for t, g in sorted(rows.items()) if (t in corpus.DEV) == (split == "dev")}
    texts = {s for group in topics.values() for q, docs, _ in group for s in (q, *docs)}
    texts.update(line for group in topics.values() for _, docs, _ in group
                 for doc in docs for line in rerank.utterances(doc))
    vectors, info = encoder.encode(texts, model_dir)
    if info["sha256"] != MODEL_SHA:
        raise ValueError("Unexpected encoder weights; use the documented model revision")
    results = {(topic, view): list(records(group, i, vectors))
               for topic, group in topics.items() for i, view in enumerate(corpus.VIEWS)}
    return results, info


def train(dev):
    if {topic for topic, _ in dev} != corpus.DEV:
        raise ValueError("Training split must match the four predeclared development topics")
    folds = {}
    for held in sorted(corpus.DEV):
        training = [(x, gold) for (t, _), records_ in dev.items() if t != held
                    for x, _, _, gold in records_]
        valid = [record for (t, _), records_ in dev.items() if t == held for record in records_]
        folds[held] = dict(n=len(valid), hit5=[])
        for penalty in PENALTIES:
            trial = rerank.fit(training, penalty)
            hits = sum(gold in encoder.order(rerank.scores(x, trial["weights"]), tie)[:5]
                       for x, tie, _, gold in valid)
            folds[held]["hit5"].append(hits)
    macro = [sum(f["hit5"][i]/f["n"] for f in folds.values())/len(folds)
             for i in range(len(PENALTIES))]
    # In a tie prefer more regularization. No test observations enter this decision.
    penalty = max(zip(macro, PENALTIES))[1]
    model = rerank.fit([(x, gold) for records_ in dev.values() for x, _, _, gold in records_], penalty)
    return model, dict(penalties=list(PENALTIES), folds=folds, macro5=[round(v, 6) for v in macro])


def evaluate(records_, weights):
    totals = Counter(n=len(records_))
    for x, tie, baselines, gold in records_:
        all_scores = dict(baselines, trained=rerank.scores(x, weights))
        ranks = {name: encoder.order(scores, tie).index(gold)+1 for name, scores in all_scores.items()}
        for name, rank in ranks.items():
            totals[name+"_hit1"] += int(rank == 1)
            totals[name+"_hit5"] += int(rank <= 5)
            totals[name+"_rr"] += 1/rank
            if name in BASELINES:
                totals[name+"_fixed5"] += int(ranks["trained"] <= 5 < rank)
                totals[name+"_broken5"] += int(rank <= 5 < ranks["trained"])
    return dict(totals)


def combine(rows):
    n = sum(d["n"] for d in rows)
    total = {k: sum(d[k] for d in rows) for k in rows[0]}
    for name in (*BASELINES, "trained"):
        total[name+"_mrr"] = round(total.pop(name+"_rr")/n, 6)
    return total


def run(cache, model_dir):
    corpus.cache(cache, fetch=False)
    rows, _, audit = corpus.prepare(cache)
    dev, dev_info = encode_split(rows, "dev", model_dir)
    fit, cv = train(dev)
    bundle = dict(use="Offline research only. PrefEval CC BY-NC 4.0; no user data.",
                  model="pairwise logistic ranker v1", frozen_encoder=encoder.MODEL,
                  encoder_revision=encoder.REV, encoder_sha256=MODEL_SHA,
                  data_revision=corpus.REV, data_sha256=corpus.DIGEST,
                  topics=sorted(corpus.DEV), penalty=fit["penalty"], weights=fit["weights"])
    locked = checksum(bundle)
    print("Model frozen before held-out scoring", locked, fit, flush=True)
    test, test_info = encode_split(rows, "test", model_dir)
    views = {}
    for view in corpus.VIEWS:
        domains = {topic: evaluate(records_, bundle["weights"])
                   for (topic, v), records_ in test.items() if v == view}
        views[view] = dict(total=combine(list(domains.values())), by_topic=domains)
        print(view, views[view]["total"], flush=True)
    if checksum(bundle) != locked:
        raise ValueError("Changed parameters during evaluation")
    stats = {k: v for k, v in fit.items() if k != "weights"}
    return bundle, dict(scope="Same-topic CPU diagnostic; previously inspected baseline domains.",
                        encoder=dict(dev=dev_info, test=test_info), data=audit, bundle_sha256=locked,
                        train=stats, leave_one_topic_out=cv, views=views)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-dir", type=Path, default=encoder.DEFAULT)
    parser.add_argument("--cache", type=Path, default=corpus.CACHE)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--weights", type=Path, default=WEIGHTS)
    args = parser.parse_args()
    bundle, result = run(args.cache, args.model_dir)
    for path, obj in ((args.weights, bundle), (args.output, result)):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(obj, indent=2) + "\n", encoding="utf8")
