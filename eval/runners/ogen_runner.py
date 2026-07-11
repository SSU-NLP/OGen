"""C-planner — the full Ogen pipeline (`structured=True`).

Standalone (``plan=None``): calls ``OgenEngine.reason``. Paired (``plan`` given): reuses
a SHARED (analysis, candidates, skeleton) so C-planner and C-composed are generated from
the byte-identical allowed-set — only the ``structured`` flag differs (closes Fatal #2 and
removes the run-analyzer-twice nondeterminism). ``reason``/`_fill` return
``{generated_spec, validated, ...}``; a missing spec is a hard error."""
from __future__ import annotations

from ..dataset import Task


def _compact(candidates):
    return [{"id": c.get("id"), "role": c.get("role"),
             "score": c.get("score"), "seed_for": c.get("seed_for", [])} for c in candidates]


def _shape(result) -> dict:
    tree = result.get("generated_spec")
    return {
        "tree": tree,
        "validated": bool(result.get("validated", False)),
        "hard_error": tree is None,
        "engine_error": result.get("error"),
        "validation_attempts": result.get("validation_attempts"),
        "candidates": result.get("candidates", []),
        "allowed_ids": result.get("allowed_ids", []),
    }


def run_ogen(engine, task: Task, plan: tuple | None = None) -> dict:
    try:
        if plan is None:
            return _shape(engine.reason(task.prompt))
        analysis, candidates, skeleton = plan
        if not candidates:
            return {"tree": None, "validated": False, "hard_error": True,
                    "engine_error": "no candidates retrieved", "validation_attempts": None,
                    "candidates": [], "allowed_ids": []}
        result = engine._fill_plan_with_llm(
            skeleton, analysis, candidates, "default", structured=True)
        result["candidates"] = _compact(candidates)
        return _shape(result)
    except Exception as e:
        return {"tree": None, "validated": False, "hard_error": True,
                "engine_error": f"{type(e).__name__}: {e}", "validation_attempts": None,
                "candidates": [], "allowed_ids": []}
