"""Offline self-application of a bounded search operator. No model or I/O.

Both a controller and a search rule are five integers in [2,8]. A controller
selects a suffix of a user's own votes. A search rule selects mutations,
including mutations to the search rule itself. Neither can edit the tests,
the objective, the code, the grant of consent, nor the release gate.
"""
from dataclasses import dataclass
from functools import lru_cache

from . import learning
from .routing import DEFAULT

SEED_RULE = (5, 4, 5, 6, 4)
START = (8,) * 5
CONTEXTS = ("recent_change", "sparse", "cold", "mixed", "consistent")
RULE_KEYS = ("focus", "stride", "shorten", "retrieve", "explore")


@dataclass(frozen=True)
class Experience:
    axis: int
    change: int
    gain: int


def checked(vector):
    if len(vector) != 5 or not all(type(v) is int and 2 <= v <= 8 for v in vector):
        raise ValueError("Expected five integers in [2,8]")
    return tuple(vector)


def propose(rule, target, history, rng, seen=(), memory="both"):
    """One mutation. Never inspect a held-out stream to choose it."""
    focus, stride, shorten, retrieve, explore = checked(rule)
    point = checked(target)
    if memory not in ("none", "wins", "both", "shuffled"):
        raise ValueError("Unknown experience mode")
    moves = []
    for axis, current in enumerate(point):
        for value in range(2, 9):
            candidate = point[:axis] + (value,) + point[axis+1:]
            if value == current or candidate in seen:
                continue
            step = value - current
            credit = 0
            if memory != "none":
                for exp in history[-12:]:
                    key = (exp.axis + 2) % 5 if memory == "shuffled" else exp.axis
                    if key == axis and step * exp.change > 0:
                        if exp.gain > 0:
                            credit += 1
                        elif exp.gain < 0 and memory != "wins":
                            credit -= 1
            bias = (shorten if step < 0 else 10 - shorten)
            locality = 1 + abs(abs(step) - (stride - 1))
            weight = bias * (3 if axis == (focus - 2) % 5 else 1) / locality
            weight *= 2 ** (max(-3, min(3, credit)) * (retrieve - 2) / 3)
            moves.append((candidate, weight + (explore - 2) / 2))
    if not moves:
        raise ValueError("Local search neighbourhood exhausted")
    return rng.choices([x[0] for x in moves], [x[1] for x in moves], k=1)[0]


def remember(old, new, gain):
    edits = [(i, b-a) for i, (a, b) in enumerate(zip(old, new)) if a != b]
    if len(edits) != 1:
        raise ValueError("Only single-axis edits can be credited")
    return Experience(*edits[0], gain)


def context(votes, gap, since_update):
    if since_update <= 3:
        return 0
    if gap >= 3:
        return 1
    if len(votes) < 4:
        return 2
    if len(set(votes[-4:])) > 1:
        return 3
    return 4


@lru_cache(maxsize=32768)
def approved(scene, current, votes):
    """Exact candidate gate with one distinct synthetic session per vote."""
    policy = dict(DEFAULT, **{scene: current})
    evidence = [dict(scene=scene, id=i, session=i, style=s, suppress=scene == "stress")
                for i, s in enumerate(votes, 1)]
    item = next(iter(learning.candidates(dict(policy=policy, evidence=evidence))), None)
    if item and item["eligible"]:
        return item["style"]
    return current


def replay(profile, scene, votes):
    """A simulated user accepts every eligible proposal. Predict before feedback."""
    profile = checked(profile)
    current = DEFAULT[scene]
    history, last_vote, last_change = (), -100, -100
    for t, vote in enumerate(votes):
        before = current
        if vote is not None:
            history = (*history[-7:], vote)
            window = profile[context(history, t-last_vote if history[:-1] else 1, t-last_change)]
            current = approved(scene, before, history[-window:])
            if before != current:
                history = ()
                last_change = t
            last_vote = t
        yield before, current
