"""Paired, cluster-level evidence for one predeclared release decision.

Every row is one independent unit, e.g. one scenario with its probe scores
already aggregated. No attempt is made to infer independence from identifiers.
See docs/gate.md for assumptions, interpretation and example usage.
"""
import math
import random
from collections.abc import Mapping


def _unit(x):
    return isinstance(x, (int, float)) and 0 <= x <= 1


def _kl(p, q):
    """Bernoulli KL, evaluated at an observed p and a hypothesized q."""
    if p == q:
        return 0.0
    if q <= 0 or q >= 1:
        return math.inf
    if p == 0:
        return -math.log1p(-q)
    if p == 1:
        return -math.log(q)
    return (p * (math.log(p) - math.log(q))
            + (1 - p) * (math.log1p(-p) - math.log1p(-q)))


def _interval(mean, radius):
    """Invert the bounded-variable Hoeffding KL tails. Round outwards."""
    if mean == 0:
        return 0.0, -math.expm1(-radius)
    if mean == 1:
        return math.exp(-radius), 1.0
    ends = []
    for outside in (0.0, 1.0):
        inside = mean
        for _ in range(60):
            middle = (inside + outside) / 2
            if _kl(mean, middle) > radius:
                outside = middle
            else:
                inside = middle
        ends.append(outside)
    return tuple(ends)


def _bounds(diffs, radius):
    # On paired observations improvements and losses are each in [0,1].
    # Do not assume the two components are independent.
    gain = math.fsum(max(0., d) for d in diffs) / len(diffs)
    loss = math.fsum(max(0., -d) for d in diffs) / len(diffs)
    gl, gu = _interval(gain, radius)
    ll, lu = _interval(loss, radius)
    return gl - lu, gu - ll


def _bootstrap(diffs, alpha, draws, seed):
    """Paired percentile diagnostic only. Identical sorted IDs share draws."""
    n = len(diffs)
    if not draws or n < 2:
        return None
    if min(diffs) == max(diffs):
        return [diffs[0], diffs[0]]
    rng = random.Random(seed)
    samples = sorted(math.fsum(rng.choices(diffs, k=n)) / n for _ in range(draws))
    trim = int(alpha * draws / 2)
    return [samples[trim], samples[-1 - trim]]


def _measure(rows, *, primary, hard, target, required, min_clusters,
             alpha, tail_log, draws, seed):
    if not isinstance(rows, Mapping):
        raise ValueError("each metric must map cluster IDs to (before, after)")
    reasons = []
    if required is not None and set(rows) != set(required):
        reasons.append("cluster_set_mismatch")
    if any(type(k) not in (str, int) or k == "" for k in rows):
        raise ValueError("cluster IDs must be nonempty strings or integers")
    valid = []
    for key in sorted(rows, key=lambda k: (type(k).__name__, k)):
        pair = rows[key]
        if (isinstance(pair, (list, tuple)) and len(pair) == 2
                and all(_unit(v) for v in pair)):
            valid.append(pair)
    n = len(valid)
    if n != len(rows):
        reasons.append("invalid_or_missing_pair")
    if n < min_clusters:
        reasons.append("too_few_clusters" if n else "no_observations")
    diffs = [b - a for a, b in valid]
    result = dict(n=n, invalid=len(rows) - n, hard=hard, primary=primary,
                  target=target, before=None, after=None, delta=None, lower=None, upper=None,
                  bootstrap=None, regressions=sum(d < 0 for d in diffs),
                  fixes=sum(d > 0 for d in diffs), reasons=reasons, status="inconclusive")
    if not n:
        return result
    before, after = zip(*valid)
    delta = math.fsum(diffs) / n
    lower, upper = _bounds(diffs, tail_log / n)
    result.update(before=math.fsum(before) / n, after=math.fsum(after) / n,
                  delta=delta, lower=lower, upper=upper,
                  bootstrap=_bootstrap(diffs, alpha, draws, seed))
    # A product veto is stronger than a test of the average difference.
    if hard and result["regressions"]:
        reasons.append("new_hard_regression")
        result["status"] = "blocked"
    if not ("invalid_or_missing_pair" in reasons or "cluster_set_mismatch" in reasons):
        if delta < target and not math.isclose(delta, target, abs_tol=1e-14, rel_tol=0.0):
            reasons.append("observed_below_target")
            result["status"] = "blocked"
    if lower <= target:
        reasons.append("lower_bound_not_above_target")
    if not reasons:
        result["status"] = "pass"
    return result


def evaluate_gate(metrics, *, primary, margins=None, hard=(), min_gain=0.0,
                  alpha=0.05, min_clusters=30, seed=42, draws=4000, looks=1,
                  expected=None):
    """Evaluate higher-is-better scores in [0,1], paired by independent cluster.

    metrics[name][cluster_id] = (before, after). A missing declared metric or
    incomplete pair cannot pass. Supply expected[name] with the frozen set of
    IDs to detect omissions of entire clusters. With multiple preplanned looks
    use the same total looks at each check. Adaptive test-set reuse is invalid.
    """
    margins = {} if margins is None else margins
    expected = {} if expected is None else expected
    if any(not isinstance(x, Mapping) for x in (metrics, margins, expected)):
        raise ValueError("metrics, margins and expected must be mappings")
    if not isinstance(hard, (list, tuple, set, frozenset)):
        raise ValueError("hard must be a collection of metric names")
    if not isinstance(primary, str) or not primary:
        raise ValueError("a primary metric name is required")
    if primary in margins or not all(_unit(v) and type(v) is not bool
                                     for v in [min_gain, *margins.values()]):
        raise ValueError("declare min_gain for primary and nonnegative margins for the rest")
    if not _unit(alpha) or not 0 < alpha < 1:
        raise ValueError("alpha must lie strictly between 0 and 1")
    if (not all(type(v) is int for v in (min_clusters, seed, draws, looks))
            or min_clusters < 2 or draws < 0 or looks < 1):
        raise ValueError("need min_clusters >= 2, draws >= 0, looks >= 1 and integer seed")
    names = set(metrics) | set(margins) | set(hard) | set(expected) | {primary}
    if not all(isinstance(k, str) and k for k in names):
        raise ValueError("metric names must be nonempty strings")
    for ids in expected.values():
        if not isinstance(ids, (set, frozenset, tuple, list)) or len(set(ids)) != len(ids):
            raise ValueError("expected IDs must form a unique list or set per metric")
    # Two tails each for the positive and negative components of every metric.
    tail_log = math.log(4 * len(names) * looks) - math.log(alpha)
    details = {}
    for name in sorted(names):
        target = min_gain if name == primary else -margins.get(name, 0.0)
        details[name] = _measure(
            metrics.get(name, {}), primary=name == primary, hard=name in hard,
            target=target, required=expected.get(name), min_clusters=min_clusters,
            alpha=alpha, tail_log=tail_log, draws=draws, seed=seed)
    blocked = [k for k, v in details.items() if v["status"] == "blocked"]
    unknown = [k for k, v in details.items() if v["status"] == "inconclusive"]
    return dict(status="blocked" if blocked else "inconclusive" if unknown else "pass",
                primary=primary, alpha=alpha, looks=looks, min_clusters=min_clusters,
                method="paired positive/negative Hoeffding-KL with Bonferroni",
                bootstrap_draws=draws, seed=seed, blocked=blocked, inconclusive=unknown,
                metrics=details)
