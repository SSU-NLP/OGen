"""Zero-UI surface router — policy-as-data response-surface routing.

Pure / deterministic (no network): the action registry is authored in ogen-core.ttl and read
via SPARQL, so a fresh engine already knows the demo actions. These tests assert each action
routes to the minimal surface, and — critically — that flipping a policy triple flips the
surface (the decision is driven by data, not hardcoded per action_id).
"""
from ogen_stream.engine import OgenEngine


def _fresh(tmp_path):
    return OgenEngine(openai_api_key="k", persistence_dir=str(tmp_path))


def test_action_registry_loaded_from_kg(tmp_path):
    eng = _fresh(tmp_path)
    pol = eng._get_action_policy()
    assert {"set_theme", "toggle_notifications", "delete_account", "show_today_data"} <= set(pol)
    theme = pol["set_theme"]
    assert theme["authority"] == "agent"
    assert theme["requiresConsent"] is False
    assert theme["reversible"] is True
    assert theme["effect"] == "theme"
    # booleans parsed from xsd:boolean literals, not strings
    assert pol["delete_account"]["reversible"] is False
    assert pol["toggle_notifications"]["requiresConsent"] is True


def test_action_dataset_surfaced_from_kg(tmp_path):
    eng = _fresh(tmp_path)
    pol = eng._get_action_policy()
    assert pol["show_today_data"]["dataset"] == "today"
    # actions without a dataset triple expose None
    assert pol["set_theme"]["dataset"] is None


def test_direct_act_for_agent_authorized_reversible(tmp_path):
    eng = _fresh(tmp_path)
    plan = eng.derive_surface_plan("set_theme", {"value": "dark"})
    assert plan["surface"] == "direct_act"
    assert plan["spec"] is None
    assert plan["effect"]["key"] == "theme"
    assert plan["effect"]["value"] == "dark"
    assert plan["audit"][0]["surface"] == "direct_act"


def test_consent_ui_for_requires_consent(tmp_path):
    eng = _fresh(tmp_path)
    plan = eng.derive_surface_plan("toggle_notifications", {"current": False})
    assert plan["surface"] == "consent_ui"
    assert plan["effect"] is None
    types = [c["type"] for c in plan["spec"]["children"]]
    assert "Toggle" in types
    # Toggle reflects the bound current state.
    toggle = next(c for c in plan["spec"]["children"] if c["type"] == "Toggle")
    assert toggle["props"]["checked"] is False


def test_consent_ui_for_irreversible_high_risk(tmp_path):
    eng = _fresh(tmp_path)
    plan = eng.derive_surface_plan("delete_account")
    assert plan["surface"] == "consent_ui"
    types = [c["type"] for c in plan["spec"]["children"]]
    assert "Button" in types  # confirm button, not a silent action


# flowbite Table primitive vocab the /assistant registry can render (closed-world).
_FLOWBITE_DATA_TYPES = {
    "Card", "Heading", "P", "Table", "TableHead", "TableHeadCell",
    "TableBody", "TableBodyRow", "TableBodyCell",
}


def _types(node):
    out = [node["type"]]
    for c in node.get("children", []) or []:
        out += _types(c)
    return out


def _table(spec):
    return next(c for c in spec["children"] if c["type"] == "Table")


def test_data_ui_renders_real_fixture_table(tmp_path):
    eng = _fresh(tmp_path)
    plan = eng.derive_surface_plan("show_today_data")
    assert plan["surface"] == "data_ui"
    spec = plan["spec"]
    assert spec["type"] == "Card"
    table = _table(spec)
    head = next(c for c in table["children"] if c["type"] == "TableHead")
    cols = [c["props"]["text"] for c in head["children"]]
    assert cols == ["user", "email", "plan", "mrr", "status"]
    body = next(c for c in table["children"] if c["type"] == "TableBody")
    assert len(body["children"]) == 4  # 4 fixture rows
    first_row = [c["props"]["text"] for c in body["children"][0]["children"]]
    assert first_row[0] == "김하늘" and first_row[1] == "h.kim@example.com"


def test_data_ui_closed_world_flowbite_only(tmp_path):
    eng = _fresh(tmp_path)
    spec = eng.derive_surface_plan("show_today_data")["spec"]
    assert set(_types(spec)) <= _FLOWBITE_DATA_TYPES


def test_data_ui_masks_pii_by_construction(tmp_path):
    eng = _fresh(tmp_path)
    spec = eng.derive_surface_plan("show_today_data", policy_ctx={"mask_pii": True})["spec"]
    table = _table(spec)
    head = next(c for c in table["children"] if c["type"] == "TableHead")
    cols = [c["props"]["text"] for c in head["children"]]
    assert "email" not in cols  # PII column dropped
    body = next(c for c in table["children"] if c["type"] == "TableBody")
    assert all(len(r["children"]) == len(cols) for r in body["children"])


def test_data_ui_deterministic(tmp_path):
    eng = _fresh(tmp_path)
    a = eng.derive_surface_plan("show_today_data")["spec"]
    b = eng.derive_surface_plan("show_today_data")["spec"]
    assert a == b


def test_data_ui_empty_state_on_missing_fixture(tmp_path, monkeypatch):
    eng = _fresh(tmp_path)
    monkeypatch.setattr(eng, "_load_data_fixture", lambda dataset: None)
    spec = eng.derive_surface_plan("show_today_data")["spec"]
    assert spec["type"] == "Card"
    assert any(c["type"] == "P" for c in spec["children"])  # empty-state message
    assert not any(c["type"] == "Table" for c in spec["children"])


def test_unknown_action_never_acts(tmp_path):
    eng = _fresh(tmp_path)
    plan = eng.derive_surface_plan("launch_missiles")
    assert plan["surface"] == "answer"
    assert plan["spec"] is None and plan["effect"] is None
    assert "registry" in plan["audit"][0]["reason"]


def test_policy_as_data_flipping_a_triple_flips_the_surface(tmp_path, monkeypatch):
    """The surface is decided by the policy values, not hardcoded per action_id: the SAME
    action_id routes differently when its consent triple changes."""
    eng = _fresh(tmp_path)
    base = {"id": "x", "label": "X", "authority": "agent", "requiresConsent": False,
            "reversible": True, "riskLevel": "low", "control": "Toggle",
            "effect": "theme", "surface": None}

    monkeypatch.setattr(eng, "_get_action_policy", lambda: {"x": dict(base)})
    assert eng.derive_surface_plan("x")["surface"] == "direct_act"

    flipped = dict(base, requiresConsent=True)
    monkeypatch.setattr(eng, "_get_action_policy", lambda: {"x": flipped})
    assert eng.derive_surface_plan("x")["surface"] == "consent_ui"

    irreversible = dict(base, reversible=False)
    monkeypatch.setattr(eng, "_get_action_policy", lambda: {"x": irreversible})
    assert eng.derive_surface_plan("x")["surface"] == "consent_ui"
