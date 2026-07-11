"""Paired stochastic comparison for the C-planner vs C-composed ablation.

Same seed drives both conditions per repeat, so metrics are paired per (task, seed).
A bootstrap percentile CI on the mean paired difference (planner − composed) plus an
exact two-sided sign test give a causal-strength read that mean±std cannot.
"""
from __future__ import annotations

import random
from math import comb


def paired_bootstrap_ci(diffs, n_boot: int = 10000, alpha: float = 0.05, seed: int = 0):
    """Percentile bootstrap CI for the mean of paired differences. Returns (mean, lo, hi)."""
    diffs = [d for d in diffs if d is not None]
    if not diffs:
        return (0.0, 0.0, 0.0)
    if len(diffs) == 1:
        return (diffs[0], diffs[0], diffs[0])
    rng = random.Random(seed)
    n = len(diffs)
    means = []
    for _ in range(n_boot):
        s = 0.0
        for _ in range(n):
            s += diffs[rng.randrange(n)]
        means.append(s / n)
    means.sort()
    lo = means[int((alpha / 2) * n_boot)]
    hi = means[min(n_boot - 1, int((1 - alpha / 2) * n_boot))]
    return (sum(diffs) / n, lo, hi)


def sign_test_p(diffs) -> float:
    """Exact two-sided sign test p-value over nonzero paired differences."""
    pos = sum(1 for d in diffs if d > 0)
    neg = sum(1 for d in diffs if d < 0)
    n = pos + neg
    if n == 0:
        return 1.0
    k = min(pos, neg)
    tail = sum(comb(n, i) for i in range(k + 1)) / (2 ** n)
    return min(1.0, 2 * tail)
