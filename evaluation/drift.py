"""Paired synthetic feedback experiments. Labels are never supplied to the learner."""
import argparse
import json
import random
from collections import Counter
from functools import lru_cache
from hashlib import sha256
from pathlib import Path

from firefly import journal, learning
from firefly.adaptation import select_window
from firefly.routing import DEFAULT, SCENES, STYLES, decide

REPORT = Path(__file__).resolve().parents[1] / "reports" / "drift.json"
METHODS = ("scene_last", "fixed_3", "fixed_8", "adaptive")
CONDITIONS = ("clean", "scattered_3", "burst_3", "early_3", "change",
              "sparse_change", "noisy_change", "noisy_stable")
HORIZON = 14
# Fixed before inspecting the second split. Use only dev for method selection.
SPLITS = {
    "dev": dict(seed=3079, streams=48, rounds=36, sparse_rate=0.5, noisy_rate=0.82, error=0.10),
    "test": dict(seed=7907, streams=240, rounds=42, sparse_rate=0.35, noisy_rate=0.65, error=0.15),
}


def generate(config):
    """One matched block covers all conditions for one simulated user/scene."""
    rng = random.Random(config["seed"])
    for _ in range(config["streams"]):
        scene = rng.choice(SCENES)
        old, new = rng.sample(STYLES, 2)
        rounds = config["rounds"]
        pivot = rng.randrange(11, rounds - HORIZON + 1)
        middle = pivot + 1
        noise = [(rng.random(), rng.random(), rng.randrange(1, len(STYLES)))
                 for _ in range(rounds)]
        fixed_errors = {
            "scattered_3": (middle - 5, middle, middle + 5),
            "burst_3": (pivot, middle, middle + 1),
            "early_3": (0, 1, 2),
        }
        block = {}
        for condition in CONDITIONS:
            changes = condition in ("change", "sparse_change", "noisy_change")
            truth, votes = [], []
            for i, (show, mistake, offset) in enumerate(noise):
                target = new if changes and i >= pivot else old
                vote = new if i in fixed_errors.get(condition, ()) else target
                if condition.startswith("noisy_"):
                    if show >= config["noisy_rate"]:
                        vote = None
                    elif mistake < config["error"]:
                        vote = STYLES[(STYLES.index(target) + offset) % len(STYLES)]
                if condition == "sparse_change" and show >= config["sparse_rate"]:
                    vote = None
                truth.append(target)
                votes.append(vote)
            block[condition] = dict(scene=scene, truth=truth, votes=votes,
                                    change_at=pivot if changes else None)
        yield block


@lru_cache(maxsize=16384)
def transition(method, scene, current, memory, vote):
    """Cached equivalent of one new feedback session on a single known scene.

    Only prior observations and this vote are available. IDs are local to a
    transition: proposals use vote order, never raw timestamps or original IDs.
    """
    if method == "scene_last":
        return vote, ()
    if method not in METHODS:
        raise ValueError("Unknown method")
    state = journal.initial()
    state["adaptive"] = method == "adaptive"
    state["policy"][scene] = current
    state["session"] = len(memory) + 1
    state["evidence"] = [dict(scene=scene, id=i, session=i, style=style, suppress=scene == "stress")
                         for i, style in enumerate(memory, 1)]
    state["revision"] = state["session"]
    journal.note(state, "", "assistant", trace=dict(scene=scene, style=current, feedback="",
                                                   learnable=True, suppress=scene == "stress"))
    journal.feedback(state, dict(id=state["messages"][-1]["id"], style=vote))
    if method == "fixed_3":
        state["evidence"] = state["evidence"][-3:]
    eligible = any(p["eligible"] for p in learning.candidates(state))
    if eligible:
        # A permissive simulator accepts every proposal, including mistakes.
        learning.change(state, scene)
    return state["policy"][scene], tuple(x["style"] for x in state["evidence"])


def predict(scene, votes):
    """Produce decisions before each vote and all accepted edits; no labels."""
    route = dict(scene=scene, override=None, suppress=scene == "stress")
    states = dict.fromkeys(METHODS, (DEFAULT[scene], ()))
    for vote in votes:
        predictions = {k: decide(route, {scene: states[k][0]})[0] for k in METHODS}
        if vote is not None:
            states = {k: transition(k, scene, *states[k], vote) for k in METHODS}
        edits = {k: states[k][0] for k in METHODS if states[k][0] != predictions[k]}
        yield predictions, edits


def recovery(hits):
    """First of two consecutive correct decisions; count non-recovery at H."""
    if len(hits) != HORIZON:
        raise ValueError("Need a complete post-change observation window")
    return next((i for i in range(HORIZON - 1) if hits[i] and hits[i + 1]), HORIZON)


def score(stream, stats):
    truth, votes, pivot = stream["truth"], stream["votes"], stream["change_at"]
    totals, metrics, paired = stats["totals"], stats["metrics"], stats["adaptive_minus"]
    totals["decisions"] += len(truth)
    totals["votes"] += sum(v is not None for v in votes)
    totals["wrong_votes"] += sum(v not in (None, y) for v, y in zip(votes, truth))
    hits = {k: [] for k in METHODS}
    for i, (pred, edits) in enumerate(predict(stream["scene"], votes)):
        y = truth[i]
        for k in METHODS:
            hit = pred[k] == y
            hits[k].append(hit)
            metrics[k]["hits"] += int(hit)
            metrics[k]["updates"] += int(k in edits)
            metrics[k]["wrong_updates"] += int(k in edits and edits[k] != y)
            metrics[k]["correct_to_wrong"] += int(hit and k in edits)
        for k in paired:
            paired[k]["fixed_decisions"] += int(hits["adaptive"][-1] and not hits[k][-1])
            paired[k]["broken_decisions"] += int(not hits["adaptive"][-1] and hits[k][-1])
    for k in paired:
        delta = sum(hits["adaptive"]) - sum(hits[k])
        paired[k]["net_hits"] += delta
        paired[k]["stream_wins"] += int(delta > 0)
        paired[k]["stream_losses"] += int(delta < 0)
        paired[k]["stream_ties"] += int(delta == 0)
    if pivot is not None:
        totals["changes"] += 1
        totals["post_decisions"] += HORIZON
        for k in METHODS:
            post = hits[k][pivot:pivot + HORIZON]
            wait = recovery(post)
            metrics[k]["post_hits"] += sum(post)
            metrics[k]["unrecovered"] += int(wait == HORIZON)
            metrics[k]["wait_sum"] += wait


def summarize(split):
    config = SPLITS[split]
    fingerprint = sha256()
    conditions = {key: dict(totals=Counter(), metrics={k: Counter() for k in METHODS},
                            adaptive_minus={k: Counter() for k in METHODS if k != "adaptive"})
                  for key in CONDITIONS}
    for block in generate(config):
        fingerprint.update(json.dumps(block, sort_keys=True, separators=(",", ":")).encode())
        for name, stream in block.items():
            score(stream, conditions[name])
    for stats in conditions.values():
        totals = stats["totals"]
        for counts in stats["metrics"].values():
            counts["hit_rate"] = round(counts["hits"] / totals["decisions"], 6)
            if totals["changes"]:
                counts["restricted_wait"] = round(counts["wait_sum"] / totals["changes"], 4)
    return dict(config=config, stream_sha256=fingerprint.hexdigest(), conditions=conditions)


def report(splits=("dev", "test")):
    # Fail loudly if the production selector is missing or not wired in.
    prefix = ("ask",) * 5 + ("step",) * 2
    adaptive = transition("adaptive", "stress", "ask", prefix, "step")[0]
    if adaptive != "step" or select_window(list(prefix) + ["step"]) != ["step"] * 3:
        raise RuntimeError("Check learning.candidates adaptive integration")
    return dict(scope="Synthetic, known scenes, automatic approval. No model or real user data.",
                horizon=HORIZON, methods=METHODS, defaults=DEFAULT,
                splits={k: summarize(k) for k in splits})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--dev-only", action="store_true")
    args = parser.parse_args()
    data = report(("dev",) if args.dev_only else ("dev", "test"))
    output = args.output or (REPORT.parents[1] / "tmp/drift-dev.json" if args.dev_only else REPORT)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("split condition N", *METHODS)
    for name, part in data["splits"].items():
        for key, group in part["conditions"].items():
            print(name, key, group["totals"]["decisions"], *(group["metrics"][m]["hits"] for m in METHODS))
