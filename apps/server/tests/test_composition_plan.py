"""Phase 2b — neuro-symbolic composition planner.

Pure / deterministic tests (no network): role derivation, the symbolic
derive_composition_plan (containment law, blueprint head-start, single-anchor
under-reach), and the role-aware _validate_ui_tree extension. The LLM fill step
is not exercised here (it requires the gateway); these cover the symbolic core.
"""
from ogen_stream.engine import (
    OgenEngine,
    ROLE_CONTAINER,
    ROLE_ACTION,
    ROLE_INPUT,
    ROLE_DISPLAY,
    LEAF_ROLES,
)
from eval.ds_to_ttl import metadata_to_ttl


def _fresh(tmp_path):
    return OgenEngine(openai_api_key="k", persistence_dir=str(tmp_path))


_DS = {
    "LoginScreen": {
        "category": "Organism",
        "label": "Login Screen",
        "hasPart": ["EmailInput", "SubmitButton"],
    },
    "EmailInput": {
        "category": "Atom",
        "label": "Email Input",
        "keywords": ["email", "input", "field"],
    },
    "SubmitButton": {
        "category": "Atom",
        "label": "Submit Button",
        "keywords": ["submit", "button"],
    },
    # Standalone — deliberately in NO component's hasPart (the under-reach case).
    "DescriptionList": {
        "category": "Molecule",
        "label": "Description List",
        "keywords": ["product", "specs", "attributes", "detail"],
    },
}


# ---------------------------------------------------------------------------
# _derive_role
# ---------------------------------------------------------------------------

def test_derive_role_action_from_keyword(engine):
    assert engine._derive_role(
        {"id": "SubmitButton", "label": "Submit", "keywords": "submit, button"}
    ) == ROLE_ACTION


def test_derive_role_input_from_keyword(engine):
    assert engine._derive_role(
        {"id": "EmailField", "label": "Email", "keywords": "email, input"}
    ) == ROLE_INPUT


def test_derive_role_container_from_keyword(engine):
    assert engine._derive_role(
        {"id": "CardGrid", "label": "Card Grid", "keywords": "grid, layout"}
    ) == ROLE_CONTAINER


def test_derive_role_container_from_composite_level(engine):
    assert engine._derive_role(
        {"id": "Dashboard", "label": "Dashboard",
         "type": "http://ogen.ai/ontology/Organism"}
    ) == ROLE_CONTAINER


def test_derive_role_selfcontained_is_leaf(engine):
    role = engine._derive_role(
        {"id": "LoginCard", "label": "Login", "selfContained": True,
         "type": "http://ogen.ai/ontology/Organism", "keywords": "grid layout"}
    )
    assert role in LEAF_ROLES  # placed whole regardless of level/keywords


def test_derive_role_explicit_uirole_wins(engine):
    # An explicit ogen:uiRole overrides keyword cues (forward-compat for source B).
    role = engine._derive_role(
        {"id": "Whatever", "label": "x",
         "uiRole": "http://ogen.ai/ontology/ActionRole",
         "keywords": "grid layout container"}
    )
    assert role == ROLE_ACTION


def test_derive_role_default_display(engine):
    assert engine._derive_role(
        {"id": "Badge", "label": "Badge", "keywords": "status"}
    ) == ROLE_DISPLAY


def test_derive_role_haspart_is_container(engine):
    # A compound with authored hasPart holds children even when its level
    # (Molecule) is not a composite level and no keyword cue applies.
    assert engine._derive_role(
        {"id": "Breadcrumb", "label": "Breadcrumb",
         "type": "http://ogen.ai/ontology/Molecule",
         "hasPart": ["BreadcrumbItem"]}
    ) == ROLE_CONTAINER


def test_derive_role_haspart_beats_leaf_keyword(engine):
    # "dropdown" matches a ROLE_INPUT (leaf) keyword; authored hasPart must win
    # so the engine is allowed to fill its DropdownItem children.
    assert engine._derive_role(
        {"id": "Dropdown", "label": "Dropdown", "keywords": "dropdown",
         "type": "http://ogen.ai/ontology/Molecule",
         "hasPart": ["DropdownItem", "DropdownHeader"]}
    ) == ROLE_CONTAINER


def test_derive_role_selfcontained_beats_haspart(engine):
    # A self-contained unit is placed whole — selfContained still wins over hasPart.
    role = engine._derive_role(
        {"id": "LoginCard", "label": "Login", "selfContained": True,
         "hasPart": ["EmailInput", "SubmitButton"]}
    )
    assert role in LEAF_ROLES


def test_derive_role_no_haspart_unchanged(engine):
    # Regression: a leaf with no hasPart is still a Display leaf.
    assert engine._derive_role(
        {"id": "Badge", "label": "Badge", "keywords": "status"}
    ) == ROLE_DISPLAY


# ---------------------------------------------------------------------------
# derive_composition_plan — generic (no blueprint) path, hand-built candidates
# ---------------------------------------------------------------------------

def _cand(cid, role, **kw):
    return {
        "id": cid, "label": cid, "role": role, "selfContained": kw.get("sc", False),
        "score": kw.get("score", 0.9), "seed_for": kw.get("seed_for", [cid]),
    }


def test_plan_generic_root_is_container(engine):
    ra = {"required_components": [{"type": "EmailInput", "keywords": ["email", "input"]}],
          "suggested_anchor": None}
    plan = engine.derive_composition_plan(ra, [_cand("EmailInput", ROLE_INPUT)])
    root = plan["root"]
    assert root["role"] == ROLE_CONTAINER
    assert root["fixed_type"] is None
    assert ROLE_CONTAINER in root["candidate_ids"]  # primitive fallback root present
    reached = [cid for ch in root["children"] for cid in ch["candidate_ids"]]
    assert "EmailInput" in reached


def test_plan_selfcontained_slot_is_leaf(engine):
    ra = {"required_components": [{"type": "LoginCard", "keywords": ["login", "form"]}],
          "suggested_anchor": None}
    plan = engine.derive_composition_plan(
        ra, [_cand("LoginCard", ROLE_DISPLAY, sc=True)]
    )
    slot = plan["root"]["children"][0]
    assert slot["selfContained"] is True
    assert slot["children"] == []  # self-contained: never expanded


def test_plan_leaf_role_slot_has_no_children(engine):
    ra = {"required_components": [{"type": "SubmitButton", "keywords": ["submit", "button"]}],
          "suggested_anchor": None}
    plan = engine.derive_composition_plan(ra, [_cand("SubmitButton", ROLE_ACTION)])
    slot = plan["root"]["children"][0]
    assert slot["role"] == ROLE_ACTION
    assert slot["children"] == []


# ---------------------------------------------------------------------------
# derive_composition_plan — real DS: under-reach + blueprint head-start
# ---------------------------------------------------------------------------

def test_plan_reaches_component_outside_any_anchor_haspart(tmp_path):
    """The headline regression: a request resolves to a component that exists in the
    catalog but is in NO organism's authored hasPart. Single-anchor traversal could
    never reach it; bottom-up multi-seed planning does."""
    eng = _fresh(tmp_path)
    eng.connect_user_data(metadata_to_ttl(_DS), force=True)

    ra = {"required_components": [
        {"type": "DescriptionList",
         "keywords": ["product", "specs", "attributes", "detail"]}
    ], "suggested_anchor": None}
    candidates = eng.multi_seed_retrieve(ra)
    assert any(c["id"] == "DescriptionList" for c in candidates)

    plan = eng.derive_composition_plan(ra, candidates)
    reached = [cid for ch in plan["root"]["children"] for cid in ch["candidate_ids"]]
    assert "DescriptionList" in reached


def test_resolve_blueprint_normalized_prefix_match(tmp_path):
    """An LLM-suggested 'ProductDetailPage' must resolve to the catalog's 'ProductDetail'
    blueprint (normalized + prefix match) instead of falling through to a generic root.
    A non-composite name collision (ButtonGroup is a Molecule) must NOT resolve."""
    eng = _fresh(tmp_path)
    eng.connect_user_data(metadata_to_ttl({
        "ProductDetail": {"category": "Organism", "label": "Product Detail",
                          "hasPart": ["Heading", "SubmitButton"]},
        "Heading": {"category": "Atom", "label": "Heading", "keywords": ["title"]},
        "SubmitButton": {"category": "Atom", "label": "Submit",
                         "keywords": ["submit", "button"]},
        "ButtonGroup": {"category": "Molecule", "label": "Button Group",
                        "hasPart": ["SubmitButton"]},  # not a composite-level blueprint
    }), force=True)

    assert (eng._resolve_blueprint("ProductDetailPage") or "").endswith("ProductDetail")
    assert (eng._resolve_blueprint("ProductDetail") or "").endswith("ProductDetail")
    # Molecule-level name collision is not a blueprint.
    assert eng._resolve_blueprint("Button") is None


def test_resolve_blueprint_containment_match(tmp_path):
    """A weak LLM abbreviates the anchor — 'Dashboard' for 'AdminDashboard' — which prefix
    matching misses (admin... is the prefix). Containment (>=5 chars) resolves it; a short
    token like 'tab' must NOT false-hit a longer blueprint name."""
    eng = _fresh(tmp_path)
    eng.connect_user_data(metadata_to_ttl({
        "AdminDashboard": {"category": "Organism", "label": "Admin Dashboard",
                           "hasPart": ["Heading", "SubmitButton"]},
        "Heading": {"category": "Atom", "label": "Heading", "keywords": ["title"]},
        "SubmitButton": {"category": "Atom", "label": "Submit", "keywords": ["submit"]},
    }), force=True)
    assert (eng._resolve_blueprint("Dashboard") or "").endswith("AdminDashboard")
    assert (eng._resolve_blueprint("admin dashboard") or "").endswith("AdminDashboard")
    # too-short / unrelated tokens do not resolve.
    assert eng._resolve_blueprint("tab") is None
    assert eng._resolve_blueprint("xyz") is None


def test_resolve_blueprint_semantic_fallback(tmp_path):
    """When string matching misses, a layout-bearing screen is resolved by MEANING: a weak
    model's loose anchor ('Registration') still finds the Signup Form; a genuinely novel
    screen with no close archetype ('kanban board') stays unresolved (no false scaffold)."""
    eng = _fresh(tmp_path)
    eng.connect_user_data(metadata_to_ttl({
        "SignupForm": {"category": "Organism", "label": "Signup Form",
                       "comment": "Sign up / create an account with name, email and password.",
                       "hasPart": ["Heading", "EmailInput"],
                       "layout": {"type": "Stack", "props": {}, "children": ["Heading", "EmailInput"]}},
        "AdminDashboard": {"category": "Organism", "label": "Admin Dashboard",
                           "comment": "Dashboard with sidebar, KPI cards and a data table.",
                           "hasPart": ["Heading", "EmailInput"],
                           "layout": {"type": "Stack", "props": {}, "children": ["Heading"]}},
        "Heading": {"category": "Atom", "label": "Heading", "keywords": ["title"]},
        "EmailInput": {"category": "Atom", "label": "Email Input", "keywords": ["email"]},
        "Stack": {"category": "Atom", "label": "Stack", "uiRole": "Container", "keywords": ["layout"]},
    }), force=True)
    # 'Registration' string-matches nothing, but means Signup Form.
    assert eng._resolve_blueprint("Registration",
                                  intent="create a new account with email and password") \
        .endswith("SignupForm")
    # A novel screen has no semantically-close blueprint -> unresolved (closed-world).
    assert eng._resolve_blueprint("kanban board with drag and drop columns") is None


def test_plan_blueprint_resolves_despite_name_suffix(tmp_path):
    eng = _fresh(tmp_path)
    eng.connect_user_data(metadata_to_ttl({
        "ProductDetail": {"category": "Organism", "label": "Product Detail",
                          "hasPart": ["Heading", "SubmitButton"]},
        "Heading": {"category": "Atom", "label": "Heading", "keywords": ["title"]},
        "SubmitButton": {"category": "Atom", "label": "Submit",
                         "keywords": ["submit", "button"]},
    }), force=True)
    ra = {"required_components": [{"type": "Heading", "keywords": ["title"]}],
          "suggested_anchor": "ProductDetailPage"}
    plan = eng.derive_composition_plan(ra, eng.multi_seed_retrieve(ra))
    assert plan["root"]["fixed_type"] == "ProductDetail"


def test_plan_blueprint_head_start_expands_haspart(tmp_path):
    """When the suggested anchor is a composite, its authored hasPart seeds the skeleton."""
    eng = _fresh(tmp_path)
    eng.connect_user_data(metadata_to_ttl(_DS), force=True)

    ra = {"required_components": [
        {"type": "EmailInput", "keywords": ["email", "input"]},
        {"type": "SubmitButton", "keywords": ["submit", "button"]},
    ], "suggested_anchor": "LoginScreen"}
    plan = eng.derive_composition_plan(ra, eng.multi_seed_retrieve(ra))

    root = plan["root"]
    assert root["fixed_type"] == "LoginScreen"
    fixed_children = {ch["fixed_type"] for ch in root["children"] if ch.get("fixed_type")}
    assert {"EmailInput", "SubmitButton"} <= fixed_children


# ---------------------------------------------------------------------------
# _validate_ui_tree — role/containment extension
# ---------------------------------------------------------------------------

def test_validate_leaf_with_children_flagged(engine):
    role_map = {"Button": ROLE_ACTION, "Card": ROLE_CONTAINER}
    node = {"type": "Button", "props": {},
            "children": [{"type": "Card", "props": {}, "children": []}]}
    errors = engine._validate_ui_tree(node, {"Button", "Card"}, {}, role_map=role_map)
    assert any("may not hold children" in e for e in errors)


def test_validate_container_with_children_ok(engine):
    role_map = {"Button": ROLE_ACTION, "Card": ROLE_CONTAINER}
    node = {"type": "Card", "props": {},
            "children": [{"type": "Button", "props": {}, "children": []}]}
    assert engine._validate_ui_tree(node, {"Button", "Card"}, {}, role_map=role_map) == []


def test_validate_role_map_none_keeps_legacy_behavior(engine):
    # No role_map → containment is NOT enforced (legacy single-anchor path unchanged).
    node = {"type": "Button", "props": {},
            "children": [{"type": "Card", "props": {}, "children": []}]}
    assert engine._validate_ui_tree(node, {"Button", "Card"}, {}) == []


# ---------------------------------------------------------------------------
# _check_completeness — the missing loop: required slots must actually be filled
# ---------------------------------------------------------------------------

def _slot(role, candidate_ids, *, optional=False, selfContained=False, fixed_type=None, children=None):
    return {"role": role, "candidate_ids": list(candidate_ids), "fixed_type": fixed_type,
            "optional": optional, "selfContained": selfContained, "children": children or []}


def _login_skeleton():
    return {"root": _slot(ROLE_CONTAINER, ["Container"], children=[
        _slot(ROLE_INPUT, ["EmailInput", "EmailField"]),
        _slot(ROLE_INPUT, ["PasswordInput"]),
        _slot(ROLE_ACTION, ["SubmitButton", "Button"]),
    ])}


def test_completeness_flags_unfilled_required_slot(engine):
    # The login seed-2 degenerate case: a lone Container, no inputs/button filled.
    tree = {"type": "Container", "props": {}, "children": []}
    errors = engine._check_completeness(tree, _login_skeleton())
    # all three required leaf slots are unfilled (root Container is satisfied)
    assert len(errors) == 3
    assert all("not filled" in e for e in errors)


def test_completeness_passes_when_required_slots_filled(engine):
    tree = {"type": "Container", "props": {}, "children": [
        {"type": "EmailInput", "props": {}, "children": []},
        {"type": "PasswordInput", "props": {}, "children": []},
        {"type": "SubmitButton", "props": {}, "children": []},
    ]}
    assert engine._check_completeness(tree, _login_skeleton()) == []


def test_completeness_selfcontained_slot_satisfied_by_self(engine):
    skeleton = {"root": _slot(ROLE_CONTAINER, ["Container"], children=[
        _slot(ROLE_DISPLAY, ["LoginCard"], selfContained=True),
    ])}
    tree = {"type": "Container", "props": {}, "children": [
        {"type": "LoginCard", "props": {}, "children": []},
    ]}
    assert engine._check_completeness(tree, skeleton) == []


def test_optional_slot_absence_is_not_an_error(engine):
    skeleton = {"root": _slot(ROLE_CONTAINER, ["Container"], children=[
        _slot(ROLE_INPUT, ["Pagination"], optional=True),
    ])}
    tree = {"type": "Container", "props": {}, "children": []}
    assert engine._check_completeness(tree, skeleton) == []


def test_plan_slot_carries_requirement_purpose(engine):
    """The fix: a slot must carry the requirement's semantic intent (purpose + original
    type) so the fill LLM knows WHAT the slot is for — not just a bare role + candidate
    list. Without this the model picks a legal-but-wrong candidate (filter slot -> Checkbox
    instead of Select), the data-explorer failure traced in diagnostics."""
    ra = {"required_components": [
        {"type": "FilterDropdown", "purpose": "narrow down data by criteria",
         "keywords": ["filter", "dropdown"]}
    ], "suggested_anchor": None}
    plan = engine.derive_composition_plan(
        ra, [_cand("Select", ROLE_INPUT, seed_for=["FilterDropdown"])])
    slot = plan["root"]["children"][0]
    assert slot.get("purpose") == "narrow down data by criteria"
    assert slot.get("intent_type") == "FilterDropdown"


def test_fill_prompt_exposes_descriptions_and_purpose(tmp_path, monkeypatch):
    """The fill prompt must carry semantic intent end-to-end: each candidate's description
    (comment) AND the slot's purpose. Without the candidate description the model can't tell
    Select (a dropdown) from Checkbox; without the slot purpose it doesn't know the slot is
    a filter. Both were absent → the data-explorer mis-fill."""
    eng = _fresh(tmp_path)
    eng.connect_user_data(metadata_to_ttl({
        "Select": {"category": "Atom", "label": "Select",
                   "comment": "Dropdown selection input.", "keywords": ["select", "dropdown"]},
    }), force=True)
    ra = {"required_components": [
        {"type": "FilterDropdown", "purpose": "narrow down data by criteria",
         "keywords": ["filter", "dropdown", "select"]}
    ], "suggested_anchor": None}
    cands = eng.multi_seed_retrieve(ra)
    skel = eng.derive_composition_plan(ra, cands)

    captured = {}

    class _Resp:
        def __init__(self):
            content = '{"type": "Container", "props": {}, "children": [{"type": "Select", "props": {}, "children": []}]}'
            self.choices = [type("C", (), {"message": type("M", (), {"content": content})()})()]

    def fake(sys_p, usr_p, max_tokens=None, json_schema=None):
        captured["u"] = usr_p
        return _Resp()

    monkeypatch.setattr(eng, "_complete", fake)
    eng._fill_plan_with_llm(skel, ra, cands, "default")

    assert "Dropdown selection input" in captured["u"]   # candidate description exposed
    assert "narrow down data by criteria" in captured["u"]  # slot purpose exposed


def test_fill_repairs_incomplete_output_via_completeness(engine, monkeypatch):
    """The integration: a degenerate first fill (a lone Container that drops the required
    input/action slots) must be REJECTED and repaired, not accepted as validated — this is
    the loop that was leaking (login seed-2). The second attempt fills the slots and passes."""
    import json as _json

    def _t(types):
        return _json.dumps({"type": "Container", "props": {},
                            "children": [{"type": t, "props": {}, "children": []} for t in types]})

    responses = iter([
        _json.dumps({"type": "Container", "props": {}, "children": []}),  # degenerate
        _t(["EmailInput", "PasswordInput", "SubmitButton"]),               # complete
    ])

    class _Resp:
        def __init__(self, content):
            self.choices = [type("C", (), {"message": type("M", (), {"content": content})()})()]

    monkeypatch.setattr(engine, "_complete", lambda s, u, max_tokens=None, json_schema=None: _Resp(next(responses)))
    result = engine._fill_plan_with_llm(_login_skeleton(), {"required_components": []}, [], "default")

    assert result["validated"] is True
    assert result["validation_attempts"] == 2  # first attempt rejected by completeness
    present = set()

    def _collect(n):
        if isinstance(n, dict):
            present.add(n.get("type"))
            for c in n.get("children") or []:
                _collect(c)

    _collect(result["generated_spec"])
    assert {"EmailInput", "PasswordInput", "SubmitButton"} <= present


def test_fill_handles_malformed_json_without_crashing(engine, monkeypatch):
    """A malformed LLM response must degrade to a renderable Fallback, not raise — the
    closed-world guarantee must survive weak-model garbage output (Phase 2c robustness)."""
    skeleton = {"root": {"role": ROLE_CONTAINER, "candidate_ids": [ROLE_CONTAINER],
                         "fixed_type": None, "optional": False, "selfContained": False,
                         "children": []}}

    class _Resp:
        class _Choice:
            class _Msg:
                content = "this is not valid json {{{"
            message = _Msg()
        choices = [_Choice()]

    monkeypatch.setattr(engine, "_complete", lambda s, u, max_tokens=None, json_schema=None: _Resp())
    result = engine._fill_plan_with_llm(skeleton, {"required_components": []}, [], "default")
    spec = result["generated_spec"]
    assert isinstance(spec, dict) and isinstance(spec.get("type"), str)  # renderable, no crash
    assert result["validated"] is False and result["fallback_count"] >= 1


# ---------------------------------------------------------------------------
# Layout-aware blueprints — ontology-guaranteed arrangement
# ---------------------------------------------------------------------------

_LAYOUT_DS = {
    "Dashboard": {
        "category": "Organism", "label": "Dashboard",
        "hasPart": ["SideNav", "Heading", "StatCard"],
        "layout": {
            "type": "Stack", "props": {"direction": "row", "gap": 4},
            "children": [
                {"type": "Region", "props": {"area": "sidebar", "width": "15rem"},
                 "children": ["SideNav"]},
                {"type": "Region", "props": {"area": "main"}, "children": [
                    "Heading",
                    {"type": "Grid", "props": {"cols": 4, "gap": 4},
                     "children": [{"part": "StatCard", "repeat": [3, 4]}]},
                ]},
            ],
        },
    },
    "SideNav": {"category": "Organism", "label": "Side Nav", "keywords": ["sidebar", "nav"]},
    "Heading": {"category": "Atom", "label": "Heading", "keywords": ["title"]},
    "StatCard": {"category": "Molecule", "label": "Stat Card", "keywords": ["card", "kpi"]},
    "Stack": {"category": "Atom", "label": "Stack", "uiRole": "Container",
              "keywords": ["stack", "layout"]},
    "Grid": {"category": "Atom", "label": "Grid", "uiRole": "Container",
             "keywords": ["grid", "layout"]},
    "Region": {"category": "Atom", "label": "Region", "uiRole": "Container",
               "keywords": ["region", "layout"]},
}


def _layout_engine(tmp_path):
    eng = _fresh(tmp_path)
    eng.connect_user_data(metadata_to_ttl(_LAYOUT_DS), force=True)
    return eng


def _layout_plan(eng):
    ra = {"required_components": [{"type": "StatCard", "keywords": ["card", "kpi"]}],
          "suggested_anchor": "Dashboard"}
    return eng.derive_composition_plan(ra, eng.multi_seed_retrieve(ra))


def test_layout_roundtrips_to_node_info(tmp_path):
    """ogen:layout JSON literal must survive metadata -> TTL -> graph -> node_info as a dict."""
    eng = _layout_engine(tmp_path)
    uri = next(n["uri"] for n in eng.nodes if n["uri"].endswith("Dashboard"))
    info = eng._get_node_properties(uri)
    assert isinstance(info.get("layout"), dict)
    assert info["layout"]["type"] == "Stack"
    # explicit uiRole on primitives -> Container role (rule 1)
    stack_uri = next(n["uri"] for n in eng.nodes if n["uri"].endswith("Stack"))
    assert eng._derive_role(eng._get_node_properties(stack_uri)) == ROLE_CONTAINER


def test_layout_blueprint_expands_into_skeleton(tmp_path):
    """A layout-bearing blueprint expands deterministically: layout containers become
    fixed_type slots carrying fixed_props; repeat [3,4] -> 3 required + 1 optional."""
    eng = _layout_engine(tmp_path)
    plan = _layout_plan(eng)
    root = plan["root"]
    assert root["fixed_type"] == "Dashboard"
    (stack,) = [s for s in root["children"] if s.get("fixed_type") == "Stack"]
    assert stack["fixed_props"] == {"direction": "row", "gap": 4}
    sidebar, main = stack["children"]
    assert sidebar["fixed_type"] == "Region"
    assert sidebar["fixed_props"]["area"] == "sidebar" and sidebar["fixed_props"]["width"] == "15rem"
    assert [c["fixed_type"] for c in sidebar["children"]] == ["SideNav"]
    grid = next(c for c in main["children"] if c.get("fixed_type") == "Grid")
    cards = [c for c in grid["children"] if c["fixed_type"] == "StatCard"]
    assert len(cards) == 4
    assert [c["optional"] for c in cards] == [False, False, False, True]


def test_layout_skeleton_is_deterministic(tmp_path):
    """Same request twice -> byte-identical skeleton (arrangement is ontology-derived)."""
    eng = _layout_engine(tmp_path)
    import json as _json
    assert _json.dumps(_layout_plan(eng), sort_keys=True) == _json.dumps(_layout_plan(eng), sort_keys=True)


def test_stamp_overwrites_llm_layout_props(tmp_path):
    """THE guarantee: whatever layout props the LLM emits, the ontology's values win —
    positionally (first Region in the row IS the sidebar)."""
    eng = _layout_engine(tmp_path)
    skeleton = _layout_plan(eng)
    tree = {"type": "Dashboard", "props": {}, "children": [
        {"type": "Stack", "props": {"direction": "column", "gap": 99}, "children": [
            {"type": "Region", "props": {"area": "main"}, "children": [
                {"type": "SideNav", "props": {}}]},
            {"type": "Region", "props": {"width": "wrong"}, "children": [
                {"type": "Heading", "props": {"text": "Hi"}},
                {"type": "Grid", "props": {"cols": 1}, "children": [
                    {"type": "StatCard", "props": {}}]}]},
        ]},
    ]}
    eng._stamp_layout_props(tree, skeleton["root"])
    stack = tree["children"][0]
    assert stack["props"] == {"direction": "row", "gap": 4}            # LLM's column/99 overwritten
    assert stack["children"][0]["props"]["area"] == "sidebar"          # positional: 1st Region = sidebar
    assert stack["children"][0]["props"]["width"] == "15rem"
    assert stack["children"][1]["props"]["area"] == "main"
    grid = next(c for c in stack["children"][1]["children"] if c["type"] == "Grid")
    assert grid["props"]["cols"] == 4                                   # ontology wins over LLM's 1
    assert stack["children"][1]["children"][0]["props"]["text"] == "Hi"  # leaf content untouched


def test_blueprint_without_layout_unchanged(tmp_path):
    """Backward compat: a hasPart-only blueprint produces the legacy flat skeleton."""
    eng = _fresh(tmp_path)
    eng.connect_user_data(metadata_to_ttl({
        "LoginScreen": {"category": "Organism", "label": "Login Screen",
                        "hasPart": ["EmailInput", "SubmitButton"]},
        "EmailInput": {"category": "Atom", "label": "Email Input", "keywords": ["email", "input"]},
        "SubmitButton": {"category": "Atom", "label": "Submit", "keywords": ["submit", "button"]},
    }), force=True)
    ra = {"required_components": [], "suggested_anchor": "LoginScreen"}
    plan = eng.derive_composition_plan(ra, eng.multi_seed_retrieve(ra))
    kids = plan["root"]["children"]
    assert sorted(k["fixed_type"] for k in kids) == ["EmailInput", "SubmitButton"]
    assert all("fixed_props" not in k for k in kids)


# --- ogen:itemTemplate — composite-internal structure a small model fills content-only -----
_ITEM_DS = {
    "Panel": {
        "category": "Organism", "label": "Panel", "hasPart": ["Menu", "Grid2"],
        "layout": {"type": "Stack", "props": {}, "children": ["Menu", "Grid2"]},
    },
    # Composite: wraps repeated items in a group (Menu -> MenuGroup -> MenuItem*3).
    "Menu": {
        "category": "Organism", "label": "Menu", "hasPart": ["MenuGroup", "MenuItem"],
        "itemTemplate": {"children": [
            {"type": "MenuGroup", "children": [{"part": "MenuItem", "repeat": [3, 3]}]},
        ]},
    },
    "MenuGroup": {"category": "Atom", "label": "Menu Group", "uiRole": "Container"},
    "MenuItem": {"category": "Atom", "label": "Menu Item",
                 "propSchema": {"label": {"type": "string", "default": "Item"}}},
    # Composite: 2-D nesting — a repeated Row each holding repeated Cells (table-like).
    "Grid2": {
        "category": "Organism", "label": "Grid2", "hasPart": ["Row", "Cell"],
        "itemTemplate": {"children": [
            {"part": "Row", "repeat": [2, 2],
             "children": [{"part": "Cell", "repeat": [3, 3], "purpose": "cell value"}]},
        ]},
    },
    "Row": {"category": "Atom", "label": "Row", "uiRole": "Container"},
    "Cell": {"category": "Atom", "label": "Cell",
             "propSchema": {"text": {"type": "string", "default": "c"}}},
    "Stack": {"category": "Atom", "label": "Stack", "uiRole": "Container",
              "keywords": ["stack", "layout"]},
}


def _item_skeleton(tmp_path):
    eng = _fresh(tmp_path)
    eng.connect_user_data(metadata_to_ttl(_ITEM_DS), force=True)
    ra = {"required_components": [{"type": "MenuItem", "keywords": ["item"]}],
          "suggested_anchor": "Panel"}
    return eng.derive_composition_plan(ra, eng.multi_seed_retrieve(ra))["root"]


def test_item_template_roundtrips_to_node_info(tmp_path):
    """ogen:itemTemplate survives metadata -> TTL -> graph -> node_info as a dict."""
    eng = _fresh(tmp_path)
    eng.connect_user_data(metadata_to_ttl(_ITEM_DS), force=True)
    uri = next(n["uri"] for n in eng.nodes if n["uri"].endswith("Menu"))
    info = eng._get_node_properties(uri)
    assert isinstance(info.get("itemTemplate"), dict)
    assert info["itemTemplate"]["children"][0]["type"] == "MenuGroup"


def test_item_template_expands_composite_in_layout(tmp_path):
    """A composite placed in a layout auto-expands its itemTemplate: Menu -> MenuGroup ->
    MenuItem*3 (structure by construction; the model only fills each MenuItem's content)."""
    root = _item_skeleton(tmp_path)
    stack = next(c for c in root["children"] if c["fixed_type"] == "Stack")
    menu = next(c for c in stack["children"] if c["fixed_type"] == "Menu")
    (group,) = menu["children"]
    assert group["fixed_type"] == "MenuGroup"
    items = group["children"]
    assert [i["fixed_type"] for i in items] == ["MenuItem", "MenuItem", "MenuItem"]


def test_item_template_nested_repeat_rows_and_cells(tmp_path):
    """Nested {part, repeat, children}: Grid2 -> Row*2, each Row -> Cell*3, and the authored
    purpose hint is indexed per repeat onto each leaf (so the fill prompt can align cells)."""
    root = _item_skeleton(tmp_path)
    stack = next(c for c in root["children"] if c["fixed_type"] == "Stack")
    grid = next(c for c in stack["children"] if c["fixed_type"] == "Grid2")
    rows = grid["children"]
    assert [r["fixed_type"] for r in rows] == ["Row", "Row"]
    for r in rows:
        cells = r["children"]
        assert [c["fixed_type"] for c in cells] == ["Cell", "Cell", "Cell"]
        assert [c.get("purpose") for c in cells] == ["cell value 1", "cell value 2", "cell value 3"]


def _walk_types(node, out=None):
    out = [] if out is None else out
    if isinstance(node, dict):
        if isinstance(node.get("type"), str):
            out.append(node["type"])
        for c in node.get("children") or []:
            _walk_types(c, out)
    return out


def test_flowbite_real_admin_dashboard_scaffold_is_populated(tmp_path):
    """Render-quality guard (deterministic, NO LLM): the real flowbite-real AdminDashboard,
    built by the symbolic scaffold alone, must NOT regress to empty shells — its composites
    expand to concrete items by construction (Table head/body cells, Sidebar items, Tabs,
    Pagination). This is the 'a small model composes without structural hallucination' promise:
    structure is guaranteed before any content is filled."""
    import json
    from collections import Counter
    from pathlib import Path
    meta = json.loads(
        (Path(__file__).resolve().parents[3] / "eval/datasets/ds/flowbite-real.metadata.json").read_text()
    )
    eng = _fresh(tmp_path)
    eng.connect_user_data(metadata_to_ttl(meta), force=True)
    # suggested_anchor resolves the AdminDashboard blueprint; layout parts are fixed so no
    # retrieval candidates are needed for the structural assertion.
    skel = eng.derive_composition_plan(
        {"required_components": [], "suggested_anchor": "AdminDashboard"}, [])
    tree = eng._scaffold_from_skeleton(skel["root"])
    counts = Counter(_walk_types(tree))
    # Table: a header row of cells + body rows of cells (was 0/0 — empty <table>).
    assert counts["TableHeadCell"] >= 4, counts
    assert counts["TableBodyCell"] >= 12, counts
    # Sidebar nav items + Tabs + Pagination present (were empty shells).
    assert counts["SidebarItem"] >= 3, counts
    assert counts["TabItem"] >= 2, counts
    assert counts["Pagination"] >= 1, counts
    # No Fallback coercion in the deterministic scaffold.
    assert counts.get("Fallback", 0) == 0, counts
