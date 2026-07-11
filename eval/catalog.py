"""Render a design system as a flat `design.md`-style catalog.

This is the baseline (C2/C2b) prompt context: instead of Ogen's KG retrieval, the
whole catalog is dumped into the prompt and the model must produce a UI spec that
stays within it. Intentionally complete (every component + props + composition) so
the baseline has the same information the Ogen pipeline can reach.
"""
from __future__ import annotations

from typing import Callable

from .ds import DesignSystem


def _header_lines(ds: DesignSystem) -> list[str]:
    return [
        f"# Design System: {ds.name}",
        "",
        "You may use ONLY the components listed below. Use the exact component id as "
        'the JSON `type`. Do not invent components or props.',
        "",
    ]


def _component_block(cid: str, meta: dict) -> list[str]:
    """The markdown lines for one component (heading + comment + props + hasPart + blank)."""
    category = meta.get("category", "")
    lines = [f"## {cid}{f'  ({category})' if category else ''}"]
    if meta.get("comment"):
        lines.append(str(meta["comment"]))
    props = meta.get("propSchema") or {}
    if isinstance(props, dict) and props:
        lines.append("Props:")
        for pname, spec in props.items():
            if not isinstance(spec, dict):
                continue
            ptype = spec.get("type", "any")
            enum = spec.get("enum")
            default = spec.get("default")
            bits = [f"type={ptype}"]
            if enum:
                bits.append(f"enum={enum}")
            if default is not None:
                bits.append(f"default={default!r}")
            lines.append(f"  - {pname}: {', '.join(bits)}")
    hp = meta.get("hasPart")
    if isinstance(hp, list) and hp:
        lines.append(f"Can contain: {', '.join(hp)}")
    lines.append("")
    return lines


def build_catalog_md(ds: DesignSystem) -> str:
    lines = _header_lines(ds)
    for cid in sorted(ds.components):
        meta = ds.components[cid]
        if not isinstance(meta, dict):
            continue
        lines.extend(_component_block(cid, meta))
    return "\n".join(lines)


def build_catalog_md_budgeted(
    ds: DesignSystem,
    budget_tokens: int,
    count_tokens: Callable[[str], tuple[int, str]],
    order: list[str] | None = None,
) -> tuple[str, set, set, int]:
    """Truncate the catalog to fit a simulated context budget (B0 / compliance regime).

    Emits the fixed header, then component blocks in priority ``order``, accumulating until
    the next *whole* block would exceed ``budget_tokens``. Truncation is per-block (never
    mid-component). This simulates a deployment whose context window cannot hold the whole
    design system; the engine is immune because it retrieves a small subgraph instead of
    inlining the catalog.

    ``order`` is the priority in which components are considered (highest first); whatever
    fits is kept. ``None`` → ``sorted(ds.components)`` = the **B1 naive baseline** (relevance-
    blind alphabetical drop). Passing a relevance ranking = the **B2 retrieval baseline**
    (keep the most relevant components that fit).

    Returns ``(md, kept_ids, dropped_ids, total_tokens)``. The header always survives so the
    baseline still sees the closed-world instruction.
    """
    priority = order if order is not None else sorted(ds.components)
    header_md = "\n".join(_header_lines(ds))
    kept: set = set()
    dropped: set = set()
    current = header_md
    for cid in priority:
        meta = ds.components.get(cid)
        if not isinstance(meta, dict):
            continue
        block = "\n".join(_component_block(cid, meta))
        candidate = current + "\n" + block
        if count_tokens(candidate)[0] <= budget_tokens:
            current = candidate
            kept.add(cid)
        else:
            dropped.add(cid)
    return current, kept, dropped, count_tokens(current)[0]


def _component_search_text(cid: str, meta: dict) -> str:
    """Mirror the engine's index text (label + keywords + comment) so the retrieval
    baseline ranks over the SAME signal the engine's neural retrieval sees (fair B2)."""
    label = meta.get("label", cid)
    parts = [str(label)]
    kw = meta.get("keywords")
    if isinstance(kw, list) and kw:
        parts.append(" ".join(str(k) for k in kw))
    if meta.get("comment"):
        parts.append(str(meta["comment"]))
    return " ".join(parts)


def rank_components_by_relevance(
    ds: DesignSystem,
    query: str,
    embed: Callable[[list[str]], "object"],
) -> list[str]:
    """Rank component ids by cosine similarity of their search-text to ``query`` (descending).

    ``embed`` maps a list of strings to a 2-D array of row vectors (e.g. a SentenceTransformer
    ``.encode``); injected so this stays unit-testable without loading a model. This is the
    naive-RAG selector for the B2 baseline — retrieval only, no symbolic composition / no
    closed-world coercion."""
    from numpy import asarray
    from sklearn.metrics.pairwise import cosine_similarity

    ids = sorted(ds.components)
    texts = [query] + [_component_search_text(cid, ds.components[cid]) for cid in ids]
    vecs = asarray(embed(texts))
    sims = cosine_similarity(vecs[:1], vecs[1:])[0]
    return [cid for _, cid in sorted(zip(sims, ids), key=lambda p: p[0], reverse=True)]
