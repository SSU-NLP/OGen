"""C-composed — the controlled ablation of the symbolic planner (`structured=False`).

Same analyzer, same multi-seed retrieval, same derived skeleton (hence the SAME
allowed-set), same prompt scaffold / schema-map / retry / Fallback coercion as C-planner.
The ONLY difference is `structured=False`: the LLM fills a flat allowed-id list with no
slot topology and no role/containment validation — isolating *structural planning* from
*component selection* (Codex Fatal #1 + #2).

Paired use (``plan`` given) shares the exact (analysis, candidates, skeleton) computed once
for the (task, seed), guaranteeing identical allowed-sets across the two conditions.
"""
from __future__ import annotations

from ..dataset import Task
from .ogen_runner import _compact, _shape


def run_composed(engine, task: Task, plan: tuple | None = None) -> dict:
    try:
        if plan is None:
            analysis = engine.analyze_requirement(task.prompt)
            candidates = engine.multi_seed_retrieve(analysis)
            skeleton = engine.derive_composition_plan(analysis, candidates) if candidates else None
        else:
            analysis, candidates, skeleton = plan
        if not candidates:
            return {"tree": None, "validated": False, "hard_error": True,
                    "engine_error": "no candidates retrieved", "validation_attempts": None,
                    "candidates": [], "allowed_ids": []}
        result = engine._fill_plan_with_llm(
            skeleton, analysis, candidates, "default", structured=False)
        result["candidates"] = _compact(candidates)
        return _shape(result)
    except Exception as e:
        return {"tree": None, "validated": False, "hard_error": True,
                "engine_error": f"{type(e).__name__}: {e}", "validation_attempts": None,
                "candidates": [], "allowed_ids": []}
