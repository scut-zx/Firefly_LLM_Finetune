"""Self-apply a finite mutation rule, then transfer only the rule to fresh tasks.

Run on synthetic streams only. No user transcripts, weight changes, or API calls.
"""
import argparse
import hashlib
import json
import random
from collections import Counter
from pathlib import Path

from firefly.evolver import START, SEED_RULE, propose, remember, replay, RULE_KEYS, CONTEXTS
from firefly.routing import DEFAULT, SCENES, STYLES
from .gate import evaluate_gate

REPORT = Path(__file__).resolve().parents[1] / "reports/recursive_memory.json"
META_SEED, TEST_SEED = 41831, 89041
GENERATIONS, CHILDREN, INNER = 6, 4, 7
CASES = 80
METHODS = ("fixed8", "fixed3", "latest", "seed_search", "random_meta", "evolved",
           "no_archive", "positive_only", "misassigned")


def family(seed, transfer=False):
    """Sample disjoint support and query episodes under one hidden user environment."""
    rng = random.Random(seed)
    rate = rng.uniform(.35, .93)
    noisy = rng.uniform(.03, .18)
    drift = rng.random() < .72
    rounds = 34 if not transfer else 44

    def episode():
        scene = rng.choice(SCENES)
        a, b, c = rng.sample(STYLES, 3)
        point = rng.randint(10, 21)
        change = drift and rng.random() < .8
        # Second preference change and correlated gaps occur only at transfer.
        again = transfer and change and rng.random() < .65
        pause = rng.randint(8, 24)
        burst = rng.randint(5, rounds-5) if rng.random() < .22 else -10
        labels, votes = [], []
        for i in range(rounds):
            y = c if again and i >= point+12 else b if change and i >= point else a
            labels.append(y)
            if (transfer and pause <= i < pause+3) or rng.random() > rate:
                vote = None
            elif burst <= i < burst + 3:
                vote = c if y != c else a
            elif rng.random() < noisy:
                vote = rng.choice([v for v in STYLES if v != y])
            else:
                vote = y
            votes.append(vote)
        yield_info = {"scene": scene, "labels": labels, "votes": votes, "pivot": point if change else None}
        return yield_info
    return dict(support=[episode() for _ in range(6)], query=[episode() for _ in range(12)], seed=seed)


def score(profile, episodes):
    """Training reward is based on synthetic outcomes, never used to predict a vote."""
    s = Counter(n=0, hits=0, updates=0, wrong=0, stable_hits=0, stable_n=0,
                recovery_hits=0, recovery_n=0)
    for sample in episodes:
        scene, pivot = sample["scene"], sample["pivot"]
        current = DEFAULT[scene]
        if profile is None:
            path = []
            for vote in sample["votes"]:
                path.append((current, vote or current))
                current = vote or current
        else:
            path = replay(profile, scene, sample["votes"])
        for t, ((before, after), label) in enumerate(zip(path, sample["labels"])):
            hit = int(before == label)
            s["n"] += 1
            s["hits"] += hit
            if after != before:
                s["updates"] += 1
                s["wrong"] += int(after != label)
            if pivot is None:
                s["stable_n"] += 1
                s["stable_hits"] += hit
            elif pivot <= t < pivot + 10:
                s["recovery_n"] += 1
                s["recovery_hits"] += hit
    # One harmful update costs two additional missed turns in this simulator.
    s["utility"] = s["hits"] - 2*s["wrong"]
    return dict(s)


def train(rule, support, seed, mode="both"):
    """Reset to the same eight-vote controller for EVERY task and every method."""
    rng = random.Random(seed)
    parent = START
    best = score(parent, support)["utility"]
    memory, seen = [], {parent}
    for _ in range(INNER):
        child = propose(rule, parent, memory, rng, seen, mode)
        seen.add(child)
        fitness = score(child, support)["utility"]
        memory.append(remember(parent, child, fitness - best))
        if fitness > best:
            best, parent = fitness, child
    return parent, memory


def meta_fitness(rule, tasks):
    # All operators use identical reset states, development examples and random seeds.
    total = 0
    for task in tasks:
        chosen, _ = train(rule, task["support"], task["seed"])
        total += score(chosen, task["query"])["utility"]
    return total


def evolve(tasks, random_control=False):
    """The selected rule generates both the next search rule and policy proposals."""
    rng = random.Random(META_SEED)
    parent, history, seen, generations = SEED_RULE, [], {SEED_RULE}, []
    best = meta_fitness(parent, tasks)
    for generation in range(GENERATIONS):
        tested = []
        for _ in range(CHILDREN):
            if random_control:
                child = tuple(rng.randint(2, 8) for _ in range(5))
                while child in seen:
                    child = tuple(rng.randint(2, 8) for _ in range(5))
            else:
                # Self-application: P drives mutations of P, not just of a task policy.
                child = propose(parent, parent, history, rng, seen)
            seen.add(child)
            fitness = meta_fitness(child, tasks)
            if not random_control:
                history.append(remember(parent, child, fitness-best))
            tested.append({"rule": list(child), "validation_utility": fitness})
        winner = max(tested, key=lambda x: x["validation_utility"])
        accepted = winner["validation_utility"] > best
        new_rule = tuple(winner["rule"]) if accepted else parent
        generations.append(dict(generation=generation+1, parent=list(parent), before=best, candidates=tested,
                                accepted=accepted, next_rule=list(new_rule), stored_trials=len(history)))
        parent, best = new_rule, max(best, winner["validation_utility"])
    return parent, generations


def compare(rule, random_rule, task):
    # Only the operator survives meta-training. Every archive here starts empty.
    results = {}
    for method in METHODS:
        config = {"fixed8": START, "fixed3": (3,)*5, "latest": None}
        if method in config:
            profile = config[method]
        else:
            strategy = {"seed_search": SEED_RULE, "random_meta": random_rule}.get(method, rule)
            mode = {"no_archive": "none", "positive_only": "wins", "misassigned": "shuffled"}.get(method, "both")
            profile, _ = train(strategy, task["support"], task["seed"], mode)
        results[method] = score(profile, task["query"])
    return results


def digest(items):
    return hashlib.sha256(json.dumps(items, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def run():
    dev = [family(META_SEED + n) for n in range(8)]
    rule, log = evolve(dev)
    random_rule, random_log = evolve(dev, True)
    testing = [family(TEST_SEED+n, transfer=True) for n in range(CASES)]
    results = [compare(rule, random_rule, task) for task in testing]
    totals = {k: dict(sum((Counter(row[k]) for row in results), Counter())) for k in METHODS}
    comparisons = {}
    for baseline in METHODS:
        if baseline == "evolved":
            continue
        deltas = [r["evolved"]["hits"] - r[baseline]["hits"] for r in results]
        comparisons[baseline] = dict(won=sum(d>0 for d in deltas), lost=sum(d<0 for d in deltas),
                                     tied=deltas.count(0), net_hits=sum(deltas))
    def pairs(field, denominator, invert=False):
        values = {}
        for idx, row in enumerate(results):
            if not row["evolved"][denominator]:
                continue
            data = [row[k][field]/row[k][denominator] for k in ("seed_search", "evolved")]
            values[str(idx)] = [1-x for x in data] if invert else data
        return values
    decision = evaluate_gate(dict(accuracy=pairs("hits", "n"), stable=pairs("stable_hits", "stable_n"),
                                  early_recovery=pairs("recovery_hits", "recovery_n"),
                                  no_wrong=pairs("wrong", "n", True)),
                             primary="accuracy", margins={"stable":.02,"early_recovery":.02,"no_wrong":.02},
                             draws=1000)
    example = testing[0]
    selected, memory = train(rule, example["support"], example["seed"])
    return dict(scope="Bounded operator self-application. Simulator, known scenes, automatic approvals.",
                dev_hash=digest(dev), transfer_hash=digest(testing), meta_tasks=len(dev), transfer_tasks=CASES,
                seed_rule=list(SEED_RULE), evolved_rule=list(rule), random_rule=list(random_rule),
                rule_fields=list(RULE_KEYS), controller_fields=list(CONTEXTS),
                budget=dict(outer_candidates=GENERATIONS*CHILDREN+1, inner_per_reset=INNER+1,
                            support_episodes=6, evaluation_episodes=12),
                lineage=log, random_lineage=random_log, totals=totals, evolved_minus=comparisons,
                sample=dict(profile=list(selected), memory=[vars(m) for m in memory]),
                decision=decision)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--output", type=Path, default=REPORT)
    output = p.parse_args().output
    report = run()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    print(report["evolved_rule"], report["decision"]["status"])
    for key, stats in report["totals"].items():
        print(key, stats)
