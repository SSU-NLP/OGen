"""Render-truthful eval: deterministic executability + the registry-consistency guard
that prevents scoring against a non-renderable catalog (the flowbite-app mistake)."""
from eval.registry import load_registry_ids
from eval.scoring.executability import executability
from eval.dataset import Task, fulfillment


REG = load_registry_ids()


def test_registry_has_real_components():
    assert {"Button", "Card", "LoginCard", "Tabs"} <= set(REG)
    assert "Fallback" not in REG          # the placeholder is NOT a renderable component
    assert "AdminDashboard" not in REG    # flowbite-only stub, never registered


def test_executable_in_registry_tree():
    tree = {"type": "Card", "props": {}, "children": [
        {"type": "Button", "props": {}, "children": []}]}
    ex = executability(tree, REG)
    assert ex.executable and ex.render_rate == 1.0 and ex.fallback_nodes == 0


def test_out_of_registry_node_is_fallback():
    tree = {"type": "AdminDashboard", "props": {}, "children": [
        {"type": "Button", "props": {}, "children": []}]}
    ex = executability(tree, REG)
    assert not ex.executable
    assert ex.fallback_nodes == 1 and ex.renderable_nodes == 1


def test_fallback_only_tree_not_executable():
    tree = {"type": "Fallback", "props": {"requested": "X"}, "children": []}
    ex = executability(tree, REG)
    assert not ex.executable and ex.fallback_nodes == 1


def test_bad_props_make_node_non_renderable():
    schema = {"Button": {"type": "object", "properties": {"label": {"type": "string"}},
                         "required": ["label"]}}
    bad = {"type": "Button", "props": {"label": 123}, "children": []}
    ex = executability(bad, REG, schema)
    assert not ex.executable and ex.schema_invalid_nodes == 1


# --- render-aware fulfillment: a capability satisfied only by a Fallback does NOT count ---

def test_fulfillment_render_aware_excludes_fallback():
    task = Task(id="t", screen="", prompt="p", gold_capabilities=["cap"])
    ds_map = {"cap": ["AdminDashboard"]}  # acceptable id is NOT in the real registry
    tree = {"type": "AdminDashboard", "props": {}, "children": []}
    legacy, _ = fulfillment(tree, task, ds_map)                       # id-presence
    aware, _ = fulfillment(tree, task, ds_map, registry_ids=REG)      # render-aware
    assert legacy == 1.0 and aware == 0.0   # renderability must not mask the miss


# --- consistency guard: the eval DS catalog must be a subset of the real registry ---

def test_flowbite_real_is_subset_of_registry():
    # flowbite-real replaced demo-ds as the active DS (2026-06-12 full switch);
    # same guard: every eval-catalog id must be a real renderable frontend component.
    import json
    from pathlib import Path
    root = Path(__file__).resolve().parents[3]
    fb_reg = load_registry_ids(
        str(root / "apps/front/src/lib/flowbite.ds.ts"), "flowbiteDesignSystem"
    )
    meta = json.loads((root / "eval/datasets/ds/flowbite-real.metadata.json").read_text())
    non_renderable = set(meta.keys()) - set(fb_reg)
    assert not non_renderable, f"flowbite-real has non-renderable ids: {sorted(non_renderable)}"


def test_flowbite_app_fails_the_guard():
    import json
    from pathlib import Path
    root = Path(__file__).resolve().parents[3]
    fb = json.loads((root / "eval/datasets/ds/flowbite-app.metadata.json").read_text())
    non_renderable = set(fb.keys()) - set(REG)
    # The guard MUST reject flowbite-app — most ids have no real component.
    assert len(non_renderable) > 100
