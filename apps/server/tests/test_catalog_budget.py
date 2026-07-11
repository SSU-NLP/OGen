"""B0 — context-budget simulation for the catalog baseline.

The compliance regime needs catalog >> context. The lab serves one 64k model, so we SIMULATE a
small context window by truncating the baseline's catalog to a token budget. The engine is
unaffected (it retrieves a small subgraph) — that asymmetry is the experiment. These tests
cover the deterministic truncation primitive (no network).
"""
from eval.catalog import (
    build_catalog_md,
    build_catalog_md_budgeted,
    rank_components_by_relevance,
)
from eval.catalog_size import count_tokens
from eval.ds import DesignSystem


def _ds(n: int) -> DesignSystem:
    """A DS with n distinct, non-trivial component blocks (so truncation is observable)."""
    comps = {}
    for i in range(n):
        cid = f"Comp{i:03d}"
        comps[cid] = {
            "category": "Atom",
            "comment": f"Component number {i} used for testing budget truncation behavior.",
            "propSchema": {"label": {"type": "string"}, "variant": {"type": "string"}},
        }
    return DesignSystem(name="t", components=comps, allowed_ids=set(comps),
                        schema_map={}, haspart={})


def _ntok(text: str) -> int:
    return count_tokens(text)[0]


def test_budget_at_or_above_full_keeps_everything():
    ds = _ds(20)
    full = build_catalog_md(ds)
    full_tok = _ntok(full)
    md, kept, dropped, total = build_catalog_md_budgeted(ds, full_tok + 100, count_tokens)
    assert dropped == set()
    assert kept == set(ds.components)
    assert total <= full_tok + 100


def test_small_budget_truncates_whole_blocks_within_budget():
    ds = _ds(40)
    budget = 300
    md, kept, dropped, total = build_catalog_md_budgeted(ds, budget, count_tokens)
    assert dropped, "a small budget must drop at least one component"
    assert kept, "the header + at least one component should survive a non-trivial budget"
    assert total <= budget, f"truncated catalog {total} tok must fit budget {budget}"
    # No partial block: every kept id appears as a full '## <id>' heading in the md.
    for cid in kept:
        assert f"## {cid}" in md
    for cid in dropped:
        assert f"## {cid}" not in md


def test_kept_and_dropped_partition_all_ids():
    ds = _ds(30)
    md, kept, dropped, total = build_catalog_md_budgeted(ds, 250, count_tokens)
    assert kept.isdisjoint(dropped)
    assert kept | dropped == set(ds.components)


def test_header_preserved_even_when_heavily_truncated():
    ds = _ds(50)
    md, kept, dropped, total = build_catalog_md_budgeted(ds, 120, count_tokens)
    # The instruction header must survive so the baseline still knows the closed-world rule.
    assert "You may use ONLY the components listed below" in md


# --- B2: priority order + retrieval ranking ---

def test_priority_order_keeps_high_priority_blocks():
    ds = _ds(40)
    # Force a specific id to the front of the priority order; under a tight budget it must
    # survive even though it sorts last alphabetically.
    target = "Comp039"
    order = [target] + [c for c in sorted(ds.components) if c != target]
    md, kept, dropped, total = build_catalog_md_budgeted(ds, 200, count_tokens, order=order)
    assert target in kept and f"## {target}" in md
    assert dropped, "a tight budget must still drop some components"
    assert total <= 200


def test_order_none_matches_alphabetical_b1_behavior():
    ds = _ds(40)
    a = build_catalog_md_budgeted(ds, 300, count_tokens)
    b = build_catalog_md_budgeted(ds, 300, count_tokens, order=sorted(ds.components))
    assert a[1] == b[1] and a[0] == b[0]  # identical kept set + md


def test_rank_by_relevance_orders_by_injected_similarity():
    ds = _ds(10)
    target = "Comp007"

    # Fake embedder: query and the target's text get vector [1,0]; everyone else [0,1].
    def fake_embed(texts):
        out = []
        for t in texts:
            is_query = t == "QQ"
            is_target = target in t  # search_text contains the id (label defaults to id)
            out.append([1.0, 0.0] if (is_query or is_target) else [0.0, 1.0])
        return out

    ranked = rank_components_by_relevance(ds, "QQ", fake_embed)
    assert ranked[0] == target  # most-similar component ranked first


def test_rag_selection_keeps_relevant_component_alpha_drops_it():
    """The B2 contrast: an alphabetically-late but relevant component is dropped by naive
    truncation (B1) yet kept by relevance ranking (B2) under the same budget."""
    ds = _ds(40)
    target = "Comp039"  # sorts last → naive (alpha) truncation drops it first

    def fake_embed(texts):
        return [[1.0, 0.0] if (t == "QQ" or target in t) else [0.0, 1.0] for t in texts]

    _, kept_alpha, _, _ = build_catalog_md_budgeted(ds, 200, count_tokens)  # B1
    order = rank_components_by_relevance(ds, "QQ", fake_embed)
    _, kept_rag, _, _ = build_catalog_md_budgeted(ds, 200, count_tokens, order=order)  # B2
    assert target not in kept_alpha  # naive truncation loses the relevant one
    assert target in kept_rag        # retrieval keeps it
