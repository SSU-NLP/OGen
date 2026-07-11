"""Retrieval diagnostic — recall@k of the multi-seed candidate set.

This bounds how much of fulfillment is gated by *retrieval* vs *planning*: a gold
capability the candidates never surface cannot be fulfilled by any downstream
generator. Because C-planner and C-composed share the SAME `multi_seed_retrieve`
candidates, recall@k is a shared diagnostic — NOT a planner-value metric.

Gold is the existing capability-level labels (``task.gold_capabilities`` +
``clean_ds_map``: capability -> acceptable component ids); no new authoring needed.
"""
from __future__ import annotations

from .. dataset import Task


def recall_at_k(
    candidates: list[dict], task: Task, clean_ds_map: dict, k: int = 8
) -> float:
    """Fraction of gold capabilities for which ≥1 acceptable component id appears in
    the top-``k`` candidates (ranked by descending score). ``candidates`` are the
    compact dicts the engine returns (``{id, role, score, seed_for}``). Pure."""
    gold = task.gold_capabilities or []
    if not gold:
        return 1.0
    ranked = sorted(
        (c for c in candidates if c.get("id")),
        key=lambda c: c.get("score", 0.0),
        reverse=True,
    )
    top_ids = {c["id"] for c in ranked[:k]}
    hit = sum(
        1 for cap in gold if top_ids & set(clean_ds_map.get(cap, []))
    )
    return hit / len(gold)
