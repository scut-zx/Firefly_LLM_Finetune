"""Offline experimental linear ranker. No model is loaded by importing this module."""
import math

FEATURES = ("word_bm25", "trigram_bm25", "cosine", "centered",
            "best_utterance", "centered_best", "mean_utterance", "word_jaccard")


def utterances(text):
    return tuple(line.strip() for line in text.splitlines() if line.strip())


def _z(values):
    """Standardize within a query, including the same candidate set for every scorer."""
    avg = math.fsum(values) / len(values)
    sigma = math.sqrt(math.fsum((x-avg)**2 for x in values) / len(values))
    if sigma < 1.e-7:
        return [0.] * len(values)
    return [min(4., max(-4., (x-avg)/sigma)) for x in values]


def _words(s):
    return set("".join(c.lower() if c.isalnum() else " " for c in s).split())


def columns(query, docs, vectors, word, trigram):
    """Generate eight query-memory features without gold labels or sample metadata.

    Supply normalized embeddings for query, documents, and their user utterances.
    Candidate lexical scores come from identically prepared BM25 indexes.
    """
    import numpy as np

    if not docs or len(docs) != len(word) or len(word) != len(trigram):
        raise ValueError("Missing memory or inconsistent lexical scores")
    q = np.asarray(vectors[query], dtype=np.float64)
    center = np.stack([vectors[d] for d in sorted(docs)]).mean(axis=0, dtype=np.float64)
    relative = q - center
    relative /= max(np.linalg.norm(relative), 1.e-12)
    terms = _words(query)
    result = []
    for i, doc in enumerate(docs):
        lines = utterances(doc)
        if not lines:
            raise ValueError("Empty memory")
        d = np.asarray(vectors[doc], dtype=np.float64)
        turns = np.stack([vectors[line] for line in lines]).astype(np.float64)
        atoms = np.vstack([d, turns])
        similarity = (atoms*q).sum(axis=1)
        diff = atoms - center
        centered = (diff*relative).sum(axis=1) / np.maximum(np.linalg.norm(diff, axis=1), 1.e-12)
        doc_terms = _words(doc)
        result.append((word[i], trigram[i], float(similarity[0]), float(centered[0]),
                       float(max(similarity[1:])), float(max(centered[1:])),
                       float(similarity[1:].mean()), len(terms & doc_terms) / max(1, len(terms | doc_terms))))
    return dict(zip(FEATURES, zip(*result)))


def matrix(raw):
    return list(zip(*(_z(raw[f]) for f in FEATURES)))


def fit(groups, penalty):
    """Minimize mean pairwise logistic loss with ridge regularization.

    Each query has equal weight. Every other same-topic document is a negative.
    A deterministic Newton solver keeps this tiny model reproducible on CPU.
    """
    import numpy as np

    if not math.isfinite(penalty) or penalty <= 0 or not groups:
        raise ValueError("Non-empty training data and positive regularization required")
    diffs, mass = [], []
    for features, target in groups:
        x = np.asarray(features, dtype=np.float64)
        if len(x) < 2 or x.shape != (len(x), len(FEATURES)) or not 0 <= target < len(x):
            raise ValueError("Invalid training example")
        diffs.append(x[target] - np.delete(x, target, axis=0))
        mass.extend([1/(len(groups)*(len(x)-1))] * (len(x)-1))
    delta = np.concatenate(diffs)
    scale = np.asarray(mass)

    def objective(theta):
        margin = (delta*theta).sum(axis=1)
        return float((np.logaddexp(0, -margin)*scale).sum() + penalty*(theta @ theta)/2)

    theta = np.zeros(len(FEATURES))
    initial = objective(theta)
    loss = initial
    for it in range(25):
        margin = (delta*theta).sum(axis=1)
        p = 1 / (1 + np.exp(np.clip(margin, -100, 100)))
        gradient = penalty*theta - (delta*(p*scale)[:, None]).sum(axis=0)
        if np.linalg.norm(gradient) < 1.e-8:
            break
        weighted = delta * (scale*p*(1-p))[:, None]
        hessian = weighted.T @ delta + penalty*np.eye(len(theta))
        step = np.linalg.solve(hessian, gradient)
        for power in range(24):
            trial = theta - step / (2**power)
            after = objective(trial)
            if after <= loss:
                theta, loss = trial, after
                break
        else:
            break
    return dict(weights=dict(zip(FEATURES, (round(float(v), 8) for v in theta))),
                queries=len(groups), comparisons=len(delta), iterations=it+1,
                loss_before=round(initial, 8), loss_after=round(loss, 8), penalty=penalty)


def scores(features, weights):
    if set(weights) != set(FEATURES) or any(not math.isfinite(w) for w in weights.values()):
        raise ValueError("Unknown model format")
    return [round(math.fsum(weights[k]*v for k, v in zip(FEATURES, row)), 8) for row in features]
