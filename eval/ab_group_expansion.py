"""Paired A/B for OGEN_GROUP_EXPANSION: baseline vs expansion run (same task x seed).

Usage: python -m eval.ab_group_expansion <baseline.jsonl> <expansion.jsonl>

Reports per-metric paired deltas (expansion - baseline) with bootstrap CI + sign
test (eval/scoring/stats.py), plus the manipulation check: |allowed_ids| growth
and how many expansion rows actually saw a wider allowed-set.
"""
from __future__ import annotations

import json
import sys

from eval.scoring.stats import paired_bootstrap_ci, sign_test_p


def _load(path: str) -> dict:
    rows = {}
    with open(path) as f:
        for line in f:
            r = json.loads(line)
            rows[(r["task"], r["seed"])] = r
    return rows


def main() -> None:
    base_path, exp_path = sys.argv[1], sys.argv[2]
    base, exp = _load(base_path), _load(exp_path)
    keys = sorted(set(base) & set(exp))
    if not keys:
        raise SystemExit("no overlapping (task, seed) pairs")
    print(f"paired n={len(keys)}  (baseline={base_path}  expansion={exp_path})\n")

    for metric in ("executable", "fulfillment", "fallback_nodes", "membership_rate"):
        b = [float(base[k].get(metric) or 0) for k in keys]
        e = [float(exp[k].get(metric) or 0) for k in keys]
        deltas = [ev - bv for bv, ev in zip(b, e)]
        mean_d, lo, hi = paired_bootstrap_ci(deltas)
        p = sign_test_p(deltas)
        print(
            f"{metric:>16}: base {sum(b)/len(b):.3f}  exp {sum(e)/len(e):.3f}  "
            f"Δ {mean_d:+.3f}  CI[{lo:+.3f},{hi:+.3f}]  sign-p {p:.3f}"
        )

    # Manipulation check: expansion must actually widen the allowed-set.
    grew = 0
    growth = []
    for k in keys:
        nb = len(base[k].get("allowed_ids") or [])
        ne = len(exp[k].get("allowed_ids") or [])
        growth.append(ne - nb)
        if ne > nb:
            grew += 1
    print(
        f"\nmanipulation check: allowed_ids grew in {grew}/{len(keys)} pairs "
        f"(mean +{sum(growth)/len(growth):.1f} ids)"
    )
    if grew == 0:
        print("⚠️  expansion never widened the allowed-set — flag inactive or fully masked")


if __name__ == "__main__":
    main()
