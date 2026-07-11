"""Baseline conditions:

- **C2 (catalog-LLM)**: dump the whole DS catalog into the prompt, ask for a UI-tree
  JSON in one shot, no enforcement.
- **C2b (catalog-LLM + validate/retry)**: same, but re-prompt with compliance errors up
  to `max_attempts` times — the validation ablation. Reuses the *same* DS-wide compliance
  scorer the engine's fix now mirrors, so validation is apples-to-apples with C1.
"""
from __future__ import annotations

import json
import os

from ..catalog import (
    build_catalog_md,
    build_catalog_md_budgeted,
    rank_components_by_relevance,
)
from ..catalog_size import count_tokens
from ..ds import DesignSystem
from ..dataset import Task
from ..scoring.compliance import score_compliance

SYSTEM = (
    "You are a UI compiler. Given a design-system catalog and a request, output ONLY a "
    "JSON object describing the UI as a tree of the form "
    '{"type": <component id>, "props": {...}, "children": [...]}. '
    "Use ONLY component ids that appear in the catalog. Do not invent components or props."
)


def run_catalog(
    client,
    model: str,
    ds: DesignSystem,
    task: Task,
    validate_retry: bool = False,
    max_attempts: int = 3,
    temperature: float = 0.0,
    seed: int | None = None,
    ctx_budget: int | None = None,
    selection: str = "alpha",
    embed=None,
    constrained: bool = False,
) -> dict:
    # Thesis regime: when a context budget is set, the baseline can only see as much of the
    # catalog as fits — it must select a subset (the engine is immune; it retrieves a
    # subgraph). selection="alpha" = naive truncation (B1); "rag" = keep the most relevant
    # components that fit, ranked by embedding similarity to the request (B2).
    if ctx_budget is not None:
        order = None
        if selection == "rag":
            if embed is None:
                raise ValueError("selection='rag' requires an embed callable")
            order = rank_components_by_relevance(ds, task.prompt, embed)
        catalog, kept_ids, dropped_ids, catalog_tokens = build_catalog_md_budgeted(
            ds, ctx_budget, count_tokens, order=order)
        truncated = bool(dropped_ids)
    else:
        catalog = build_catalog_md(ds)
        catalog_tokens = count_tokens(catalog)[0]
        kept_ids, dropped_ids, truncated = set(ds.components), set(), False
    base_user = f"{catalog}\n\n# Request\n{task.prompt}\n\nReturn ONLY the UI JSON object."
    # Fairness control: a constrained baseline gets the SAME decoder-level membership
    # guarantee as the engine (type ∈ retrieved ids, well-formed JSON) but NO symbolic
    # skeleton — so engine-vs-this isolates the value of structure + binding, not just
    # "the engine has constrained decoding and the baseline doesn't".
    response_format = {"type": "json_object"}
    if constrained:
        from ogen_stream.engine import build_tree_schema, _loads_lenient
        schema = build_tree_schema(set(kept_ids))
        response_format = {"type": "json_schema",
                           "json_schema": {"name": "uitree", "schema": schema}}
    else:
        from ogen_stream.engine import _loads_lenient
    feedback = ""
    tree = None
    raw = ""
    attempts = 0
    limit = max_attempts if validate_retry else 1

    # Bound generation identically to the engine (OgenEngine._complete reads the same
    # env vars) so the baseline is FAIR (same output budget) and cannot hang the run on a
    # runaway/degenerate response — a weak model fed the whole catalog can ramble for ages.
    max_tokens = int(os.getenv("OGEN_MAX_TOKENS", "3072"))
    request_timeout = float(os.getenv("OGEN_REQUEST_TIMEOUT", "120"))

    api_error = None
    for _ in range(limit):
        attempts += 1
        try:
            extra = ({"extra_body": {"chat_template_kwargs": {"enable_thinking": False}}}
                     if os.getenv("OGEN_DISABLE_THINKING", "0") == "1" else {})
            resp = client.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": SYSTEM},
                    {"role": "user", "content": base_user + feedback},
                ],
                response_format=response_format,
                temperature=temperature,
                seed=seed,
                max_tokens=max_tokens,
                timeout=request_timeout,
                **extra,
            )
            raw = resp.choices[0].message.content or ""
        except Exception as e:
            # e.g. context-length 400 when the catalog is too big for the model's
            # window — a real result (baseline can't fit a large catalog), not a crash.
            api_error = f"{type(e).__name__}: {e}"
            tree = None
            break
        try:
            tree = _loads_lenient(raw)
        except Exception:
            tree = None

        if not validate_retry:
            break
        if tree is None:
            feedback = "\n\n[Your previous output was not valid JSON. Return ONLY a JSON object.]"
            continue
        res = score_compliance(tree, ds)
        if res.valid_spec:
            break
        errs = (res.membership_errors + res.schema_errors)[:10]
        feedback = "\n\n[Fix these issues from your previous attempt:]\n" + "\n".join(errs)

    return {"tree": tree, "raw": raw, "attempts": attempts, "hard_error": tree is None,
            "api_error": api_error, "budget": ctx_budget, "catalog_tokens": catalog_tokens,
            "truncated": truncated, "dropped_ids": sorted(dropped_ids), "selection": selection}
