"""Opt-in change-point detection for an individual scene's explicit votes.

A change in the effective window can only affect a proposal. The caller owns
the complete evidence, approval requirement, safety checks and rollback.
"""
from collections import Counter
from fractions import Fraction

from .routing import STYLES


def _likelihood(sequence):
    """Probability of this ordered sequence under a symmetric Dirichlet(1/2)."""
    counts = Counter()
    num = den = 1
    for i, vote in enumerate(sequence):
        num *= 2 * counts[vote] + 1
        den *= 2 * i + len(STYLES)
        counts[vote] += 1
    return Fraction(num, den)


def select_window(votes: list[str]) -> list[str]:
    """Return a fresh suffix, oldest first, without discarding any stored votes.

    Compare one categorical distribution to a mixture over all eligible split
    locations. The small window makes exact rational arithmetic inexpensive.
    Require a supported *change of mode* as well as statistical evidence.
    """
    history = votes[-8:]
    if any(v not in STYLES for v in history):
        raise ValueError("Unknown feedback style")
    if len(history) < 5 or len(set(history)) == 1:
        return history
    splits = [(history[:i], history[i:]) for i in range(2, len(history) - 1)]
    mass = [_likelihood(a) * _likelihood(b) for a, b in splits]
    if sum(mass) < 4 * len(splits) * _likelihood(history):
        return history
    # Equal support prefers the longer suffix. Keep a possible third opinion
    # in the model, but never let it replace an unambiguous new consensus.
    for _, (left, right) in sorted(zip(mass, splits), key=lambda x: x[0], reverse=True):
        if len(right) < 3 or right.count(right[-1]) * 4 < 3 * len(right):
            continue
        old, n = Counter(left).most_common(1)[0]
        if n * 2 > len(left) and old != right[-1]:
            return right
    return history
