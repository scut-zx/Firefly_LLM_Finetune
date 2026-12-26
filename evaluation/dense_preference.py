"""Local CPU encoder on PrefEval. No external calls, generation, or weight updates."""
import argparse
import hashlib
import json
import os
from collections import Counter
from pathlib import Path

from evaluation import public_prefeval as corpus

MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
REV = "e8f8c211226b894fcb81acc59f3b34ba3efd5f42"
DEFAULT = Path.home() / ".cache/huggingface/hub" / ("models--" + MODEL.replace("/", "--")) / "snapshots" / REV
REPORT = Path(__file__).resolve().parents[1] / "reports/dense_prefeval.json"


def encode(texts, path):
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TOKENIZERS_PARALLELISM"] = "false"
    import torch
    import transformers
    torch.set_num_threads(4)
    tok = transformers.AutoTokenizer.from_pretrained(path, local_files_only=True, trust_remote_code=False)
    model = transformers.AutoModel.from_pretrained(path, local_files_only=True, trust_remote_code=False,
                                                     use_safetensors=True).to("cpu").eval()
    texts = sorted(set(texts), key=lambda s: (len(s), s))
    result = {}
    with torch.inference_mode():
        for i in range(0, len(texts), 32):
            batch = texts[i:i+32]
            data = tok(batch, padding=True, truncation=True, max_length=128, return_tensors="pt")
            hidden = model(**data).last_hidden_state
            mask = data["attention_mask"].unsqueeze(-1)
            pooled = (hidden * mask).sum(1) / mask.sum(1).clamp(min=1)
            matrix = torch.nn.functional.normalize(pooled, dim=1).numpy()
            result.update(zip(batch, matrix))
            if i % 800 == 0:
                print("Encoded", i, "/", len(texts), flush=True)
    with (path / "model.safetensors").open("rb") as file:
        digest = hashlib.sha256()
        for block in iter(lambda: file.read(1048576), b""):
            digest.update(block)
    return result, dict(texts=len(texts), torch=str(torch.__version__), transformers=transformers.__version__,
                        embedding_dim=matrix.shape[1], sha256=digest.hexdigest())


def order(values, tie):
    return sorted(range(len(values)), key=lambda i: (-values[i], tie[i]))


def evaluate(group, view, noise, emb):
    """No ranking function receives the gold index or option order."""
    import numpy as np
    pool = noise or [m[view] for _, m, _ in group]
    index = corpus.Index(pool, 0)
    base = np.stack([emb[d] for d in pool])
    result = Counter(n=len(group))
    for k, (query, memories, answers) in enumerate(group):
        memory = memories[view]
        docs = pool + [memory] if noise else pool
        gold = len(pool) if noise else k
        tie = [corpus.tie_order(query, d) for d in docs]
        lexical = index.scores(query, memory if noise else None)
        dense = (base * emb[query]).sum(axis=1).tolist()
        if noise:
            dense.append(float(emb[memory] @ emb[query]))
        dense = [round(s, 6) for s in dense]
        combined = [1/(10+w) + 1/(10+v) for w, v in zip(corpus.midranks(lexical), corpus.midranks(dense))]
        ranks = {key: order(values, tie) for key, values in
                 (("word", lexical), ("dense", dense), ("fusion", combined))}
        for name, ranked in ranks.items():
            result[name+"_hit1"] += int(gold == ranked[0])
            result[name+"_hit5"] += int(gold in ranked[:5])
        old, new = (gold in ranks[name][:5] for name in ("word", "dense"))
        result["fixed5"] += int(new and not old)
        result["broken5"] += int(old and not new)

        # Compare the same untrained scorer with query only / top-1 / oracle evidence.
        choices = sorted(answers, key=lambda s: corpus.tie_order(query, s))
        def pick(doc):
            vector = emb[query] if doc is None else emb[query] + emb[doc]
            return max(choices, key=lambda c: round(float(vector @ emb[c]), 6))
        selected = {key: pick(doc) == answers[0] for key, doc in
                    (("none", None), ("word", docs[ranks["word"][0]]),
                     ("dense", docs[ranks["dense"][0]]), ("oracle", memory))}
        for key, good in selected.items():
            result["mcq_"+key] += int(good)
        result["mcq_fixed"] += int(selected["dense"] and not selected["word"])
        result["mcq_broken"] += int(selected["word"] and not selected["dense"])
    return dict(result)


def run(model_dir):
    corpus.cache(corpus.CACHE)
    rows, noise, audit = corpus.prepare(corpus.CACHE)
    groups = {t: g for t, g in sorted(rows.items()) if t not in corpus.DEV}
    texts = [s for g in groups.values() for q, m, answers in g for s in (q, *m, *answers)]
    emb, info = encode(texts + noise, model_dir)
    result = dict(scope="Custom retrieval + cosine choice probe. No generative preference score.",
                  model=MODEL, revision=REV, data_revision=corpus.REV, data_hash=corpus.DIGEST,
                  backend="cpu", max_tokens=128, **info, audit=audit, pools={})
    for pool, background in (("same_topic", []), ("inter_turns", noise)):
        result["pools"][pool] = {}
        for i, view in enumerate(corpus.VIEWS):
            stats = {t: evaluate(g, i, background, emb) for t, g in groups.items()}
            total = {key: sum(v[key] for v in stats.values()) for key in next(iter(stats.values()))}
            result["pools"][pool][view] = dict(total=total, by_topic=stats)
            print(pool, view, total, flush=True)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--model-dir", type=Path, default=DEFAULT)
    parser.add_argument("--output", type=Path, default=REPORT)
    args = parser.parse_args()
    report = run(args.model_dir)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
