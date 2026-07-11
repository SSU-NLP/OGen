# ---------------------------------------------------------------------------
# OGEN_MODEL env var
# ---------------------------------------------------------------------------

def test_model_default(tmp_path, monkeypatch):
    """OGEN_MODEL unset → engine.model is 'gpt-5'.
    Hermetic: explicitly clear OGEN_MODEL (a developer's .env may set it) and use
    a fresh engine rather than the session fixture."""
    monkeypatch.delenv("OGEN_MODEL", raising=False)
    from ogen_stream.engine import OgenEngine

    eng = OgenEngine(openai_api_key="test-key", persistence_dir=str(tmp_path))
    assert eng.model == "gpt-5"


def test_model_from_env(tmp_path, monkeypatch):
    """OGEN_MODEL set before engine construction → engine.model picks it up.
    Uses a fresh engine (not session fixture) to avoid module cache interference."""
    monkeypatch.setenv("OGEN_MODEL", "gpt-4o")
    from ogen_stream.engine import OgenEngine

    eng = OgenEngine(openai_api_key="test-key", persistence_dir=str(tmp_path))
    assert eng.model == "gpt-4o"


# ---------------------------------------------------------------------------
# Sampling config: temperature + seed (fair, reproducible generation)
# ---------------------------------------------------------------------------

def test_default_temperature_is_0_7(tmp_path, monkeypatch):
    monkeypatch.delenv("OGEN_TEMPERATURE", raising=False)
    from ogen_stream.engine import OgenEngine

    eng = OgenEngine(openai_api_key="test-key", persistence_dir=str(tmp_path))
    assert eng.temperature == 0.7
    assert eng.seed is None


def test_temperature_from_env(tmp_path, monkeypatch):
    monkeypatch.setenv("OGEN_TEMPERATURE", "0.2")
    from ogen_stream.engine import OgenEngine

    eng = OgenEngine(openai_api_key="test-key", persistence_dir=str(tmp_path))
    assert eng.temperature == 0.2


def test_complete_threads_temperature_and_seed(engine):
    """Every engine LLM call goes through _complete, which must pass the configured
    temperature + seed so C1 sampling is symmetric with the baseline and reproducible."""
    captured = {}

    class _FakeCompletions:
        def create(self, **kwargs):
            captured.update(kwargs)
            msg = type("M", (), {"content": "{}"})()
            choice = type("C", (), {"message": msg})()
            return type("R", (), {"choices": [choice]})()

    engine.client.chat.completions = _FakeCompletions()
    engine.temperature = 0.7
    engine.seed = 42
    engine._complete("system text", "user text")

    assert captured["temperature"] == 0.7
    assert captured["seed"] == 42
    assert captured["model"] == engine.model
    assert captured["messages"][0]["role"] == "system"
    assert captured["messages"][1]["content"] == "user text"
    assert captured["response_format"] == {"type": "json_object"}


def test_complete_max_tokens_override(engine):
    """The fill step passes a tighter max_tokens to bound weak-model runaway generation;
    absent an override, the global cap is used."""
    captured = {}

    class _Fake:
        def create(self, **kwargs):
            captured.update(kwargs)
            msg = type("M", (), {"content": "{}"})()
            return type("R", (), {"choices": [type("C", (), {"message": msg})()]})()

    engine.client.chat.completions = _Fake()
    engine.max_tokens = 3072
    engine._complete("s", "u", max_tokens=1536)
    assert captured["max_tokens"] == 1536
    engine._complete("s", "u")
    assert captured["max_tokens"] == 3072


def test_build_tree_schema_constrains_type_bounded_and_excludes_fallback():
    from ogen_stream.engine import build_tree_schema, FALLBACK_COMPONENT_ID
    s = build_tree_schema({"Button", "Card", "Alert", FALLBACK_COMPONENT_ID}, max_depth=2, max_children=5)
    assert s["properties"]["type"]["enum"] == ["Alert", "Button", "Card"]   # sorted, Fallback excluded
    assert s["required"] == ["type"] and s["additionalProperties"] is False
    # bounded: maxItems per level, and depth terminates (leaf at max_depth has no children)
    assert s["properties"]["children"]["maxItems"] == 5
    child = s["properties"]["children"]["items"]          # depth 1
    leaf = child["properties"]["children"]["items"]       # depth 2 = max → leaf
    assert "children" not in leaf["properties"]


def test_build_skeleton_schema_forces_required_children_and_excludes_fallback():
    from ogen_stream.engine import build_skeleton_schema, FALLBACK_COMPONENT_ID
    skeleton = {"root": {"candidate_ids": ["LoginForm"], "children": [
        {"candidate_ids": ["Heading"], "optional": True},
        {"candidate_ids": ["InputField"]},
        {"candidate_ids": ["Button"]},
    ]}}
    allowed = {"LoginForm", "Heading", "InputField", "Button", FALLBACK_COMPONENT_ID}
    s = build_skeleton_schema(skeleton, allowed)
    assert s["properties"]["type"]["enum"] == ["LoginForm"]
    assert FALLBACK_COMPONENT_ID not in s["properties"]["type"]["enum"]
    # positional enforcement: prefixItems in slot order, no extras, children required.
    # NO minItems (breaks xgrammar structural-tag compilation → silent fallback) and
    # NO anyOf (per-item/order-free → a weak model legally repeats one branch).
    assert "children" in s["required"]
    import json as _json
    ch = s["properties"]["children"]
    assert "minItems" not in ch and "anyOf" not in _json.dumps(ch)
    assert len(ch["prefixItems"]) == 3 and ch["items"] is False
    assert ch["prefixItems"][0]["properties"]["type"]["enum"] == ["Heading"]
    # leaf slots terminate (no children requirement → no infinite depth)
    assert all("children" not in cs.get("required", []) for cs in ch["prefixItems"])


def test_complete_sends_json_schema_when_provided(engine):
    """A json_schema arg becomes a response_format json_schema (grammar-constrained); absent
    it, the plain json_object form is used."""
    captured = {}

    class _Fake:
        def create(self, **kwargs):
            captured.update(kwargs)
            msg = type("M", (), {"content": "{}"})()
            return type("R", (), {"choices": [type("C", (), {"message": msg})()]})()

    engine.client.chat.completions = _Fake()
    engine.json_mode = True
    schema = {"type": "object", "properties": {"type": {"enum": ["Button"]}}}
    engine._complete("s", "u", json_schema=schema)
    assert captured["response_format"]["type"] == "json_schema"
    assert captured["response_format"]["json_schema"]["schema"] == schema
    engine._complete("s", "u")
    assert captured["response_format"] == {"type": "json_object"}


def test_complete_degrades_when_backend_rejects_response_format(engine):
    """On-device oMLX/MLX backends may 400 on response_format/seed. _complete must strip
    them, retry, and latch the capability off for the rest of the run (gpt-5 path unchanged)."""
    import httpx
    from openai import BadRequestError
    calls = []

    class _FakeCompletions:
        def create(self, **kwargs):
            calls.append(kwargs)
            if "response_format" in kwargs:
                raise BadRequestError("response_format is not supported",
                                      response=httpx.Response(400, request=httpx.Request("POST", "http://x")),
                                      body=None)
            msg = type("M", (), {"content": "{}"})()
            return type("R", (), {"choices": [type("C", (), {"message": msg})()]})()

    engine.client.chat.completions = _FakeCompletions()
    engine.json_mode = True
    engine.use_seed = True
    engine._complete("s", "u")

    assert len(calls) == 2                       # first failed on response_format, retried
    assert "response_format" not in calls[1]     # stripped on retry
    assert engine.json_mode is False             # latched off
    engine._complete("s", "u")                   # subsequent calls skip the extension
    assert len(calls) == 3 and "response_format" not in calls[2]


def test_normalize_requirement_analysis_coerces_weak_model_shapes():
    """Weak on-device models emit a bare array or required_components as plain strings.
    The pipeline assumes a dict with list-of-dicts; normalise both so multi_seed_retrieve
    never hits 'list' object has no attribute 'get' or silently drops string requirements."""
    from ogen_stream.engine import _normalize_requirement_analysis as norm

    # Bug A: a bare top-level array (1.5B 'Requirement Analysis: [...]')
    a = norm([{"type": "button"}, "search bar"])
    assert isinstance(a, dict)
    assert a["required_components"] == [{"type": "button", "keywords": []},
                                        {"type": "search bar", "keywords": []}]

    # Bug B: required_components as plain strings → coerced to dicts with a usable type
    b = norm({"required_components": ["breadcrumb", "save button"], "user_intent": "x"})
    assert all(isinstance(c, dict) and c["type"] and isinstance(c["keywords"], list)
               for c in b["required_components"])
    assert [c["type"] for c in b["required_components"]] == ["breadcrumb", "save button"]

    # canonical shape passes through, keywords/purpose preserved
    c = norm({"required_components": [{"type": "Select", "purpose": "filter", "keywords": ["k"]}],
              "user_intent": "u", "suggested_anchor": "Dash", "required_features": ["f"]})
    assert c["required_components"][0]["purpose"] == "filter"
    assert c["suggested_anchor"] == "Dash" and c["required_features"] == ["f"]

    # garbage / empty → safe empty canonical dict (no crash downstream)
    g = norm("not json at all")
    assert g["required_components"] == [] and isinstance(g["required_features"], list)


def test_loads_lenient_handles_fenced_and_prose_json():
    """Small on-device models ignore response_format and emit fenced/prose JSON.
    _loads_lenient must recover the object; truly empty input → {}; garbage → raises."""
    import json as _json
    from ogen_stream.engine import _loads_lenient
    assert _loads_lenient('{"ok": true}') == {"ok": True}
    assert _loads_lenient('```json\n{"a": 1}\n```') == {"a": 1}
    assert _loads_lenient('Here is the JSON you asked for:\n```json\n{"a": 1}\n```\nDone') == {"a": 1}
    assert _loads_lenient('Sure! {"type": "DashboardPage", "children": []} hope that helps') \
        == {"type": "DashboardPage", "children": []}
    assert _loads_lenient("") == {}
    import pytest
    with pytest.raises(_json.JSONDecodeError):
        _loads_lenient("no json here at all")


# ---------------------------------------------------------------------------
# _validate_ui_tree
# ---------------------------------------------------------------------------

ALLOWED = {"Button", "Card", "Input"}
SCHEMA_MAP = {
    "Button": {
        "type": "object",
        "properties": {"label": {"type": "string"}},
        "required": ["label"],
    }
}


def test_validate_valid_tree(engine):
    node = {"type": "Button", "props": {"label": "Click"}, "children": []}
    assert engine._validate_ui_tree(node, ALLOWED, SCHEMA_MAP) == []


def test_validate_unknown_component(engine):
    node = {"type": "FakeWidget", "props": {}, "children": []}
    errors = engine._validate_ui_tree(node, ALLOWED, {})
    assert any("not included in AllowedComponentIds" in e for e in errors)


def test_validate_missing_props(engine):
    node = {"type": "Button", "children": []}
    errors = engine._validate_ui_tree(node, ALLOWED, SCHEMA_MAP)
    assert any("missing 'props'" in e for e in errors)


def test_validate_schema_violation(engine):
    node = {"type": "Button", "props": {"label": 123}, "children": []}
    errors = engine._validate_ui_tree(node, ALLOWED, SCHEMA_MAP)
    assert any("schema violation" in e for e in errors)


def test_validate_nested_invalid_child(engine):
    node = {
        "type": "Card",
        "props": {},
        "children": [{"type": "FakeWidget", "props": {}, "children": []}],
    }
    errors = engine._validate_ui_tree(node, ALLOWED, {})
    assert any("FakeWidget" in e for e in errors)


# ---------------------------------------------------------------------------
# _coerce_unknown_to_fallback — closed-world honesty: never emit an out-of-catalog
# node; rewrite it to the reserved Fallback component, preserving valid children.
# ---------------------------------------------------------------------------

def test_coerce_rewrites_oob_node_and_preserves_valid_children(engine):
    from ogen_stream.engine import FALLBACK_COMPONENT_ID

    tree = {
        "type": "Card",
        "props": {},
        "children": [
            {"type": "DefinitionList", "props": {"x": 1},
             "children": [{"type": "Button", "props": {}, "children": []}]},
        ],
    }
    coerced, n = engine._coerce_unknown_to_fallback(tree, ALLOWED)
    assert n == 1
    oob = coerced["children"][0]
    assert oob["type"] == FALLBACK_COMPONENT_ID
    assert oob["props"]["requested"] == "DefinitionList"          # original type preserved
    assert oob["children"][0]["type"] == "Button"                # valid child survives
    # result is fully membership-clean against allowed ∪ {Fallback}
    assert engine._validate_ui_tree(coerced, ALLOWED | {FALLBACK_COMPONENT_ID}, {}) == []


def test_coerce_leaves_valid_tree_unchanged(engine):
    tree = {"type": "Card", "props": {},
            "children": [{"type": "Button", "props": {}, "children": []}]}
    coerced, n = engine._coerce_unknown_to_fallback(tree, ALLOWED)
    assert n == 0
    assert coerced == tree


def test_coerce_wraps_non_object_and_fixes_missing_props(engine):
    from ogen_stream.engine import FALLBACK_COMPONENT_ID

    tree = {"type": "Card", "children": ["stray text",
                                         {"type": "Bogus"}]}  # no props on either
    coerced, n = engine._coerce_unknown_to_fallback(tree, ALLOWED)
    assert n == 2
    assert isinstance(coerced["props"], dict)                    # missing props filled
    assert coerced["children"][0]["type"] == FALLBACK_COMPONENT_ID
    assert coerced["children"][1]["type"] == FALLBACK_COMPONENT_ID
    assert engine._validate_ui_tree(coerced, ALLOWED | {FALLBACK_COMPONENT_ID}, {}) == []


# ---------------------------------------------------------------------------
# _build_component_schema_map
# ---------------------------------------------------------------------------

def test_build_schema_map_includes_with_schema(engine):
    children = [
        {"id": "Button", "propSchema": {"type": "object", "properties": {}}},
        {"id": "Card"},   # no propSchema → excluded
        "not_a_dict",     # ignored
    ]
    schema_map = engine._build_component_schema_map(children)
    assert "Button" in schema_map
    assert "Card" not in schema_map


def test_build_schema_map_empty(engine):
    assert engine._build_component_schema_map([]) == {}


# ---------------------------------------------------------------------------
# propschema_to_jsonschema (Ogen propSchema -> real JSON Schema)
# ---------------------------------------------------------------------------

def test_propschema_conversion_enforces_type_and_enum(engine):
    """The Ogen propSchema format must be converted so Draft7 actually enforces
    declared prop types/enums (raw, it is vacuous)."""
    from ogen_stream.engine import propschema_to_jsonschema

    ogen = {
        "label": {"type": "string", "default": "Login"},
        "variant": {"type": "string", "enum": ["primary", "secondary"]},
    }
    converted = propschema_to_jsonschema(ogen)
    assert converted["type"] == "object"
    assert converted["properties"]["label"]["type"] == "string"

    # A wrong type and a bad enum value must now be caught via the schema map.
    schema_map = {"Button": converted}
    bad = {"type": "Button", "props": {"label": 123, "variant": "nope"}, "children": []}
    errors = engine._validate_ui_tree(bad, {"Button"}, schema_map)
    assert any("schema violation" in e for e in errors)


def test_propschema_conversion_idempotent_for_real_schema(engine):
    """An already-valid JSON Schema must pass through unchanged."""
    from ogen_stream.engine import propschema_to_jsonschema

    real = {"type": "object", "properties": {"label": {"type": "string"}}}
    assert propschema_to_jsonschema(real) == real


def test_propschema_conversion_handles_array_types(engine):
    from ogen_stream.engine import propschema_to_jsonschema

    converted = propschema_to_jsonschema({"items": {"type": "string[]"}})
    assert converted["properties"]["items"]["type"] == "array"
    assert converted["properties"]["items"]["items"]["type"] == "string"


# ---------------------------------------------------------------------------
# KG index
# ---------------------------------------------------------------------------

SAMPLE_TTL = """
@prefix ex: <http://ogen.ai/ontology/> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
<http://myapp.com/ui/Button> a ex:Atom ; rdfs:label "Button" ; ex:keywords "click, cta" .
<http://myapp.com/ui/Card> a ex:Molecule ; rdfs:label "Card" ;
    ex:hasPart <http://myapp.com/ui/Button> .
"""


def test_index_includes_components_excludes_properties(tmp_path):
    """Index must contain UI components but not the ontology's property defs.

    The core ontology gives rdfs:label to ~34 property definitions (onClick,
    hasPart, variant, ...). _build_index filters to the ex:UIElement subtree so
    those schema nodes stay out of the anchor candidate set.

    Uses a fresh engine (not the session fixture, which is READ-ONLY)."""
    from ogen_stream.engine import OgenEngine

    eng = OgenEngine(openai_api_key="test-key", persistence_dir=str(tmp_path))
    eng.load_user_data_from_string(SAMPLE_TTL)

    labels = {n["label"] for n in eng.nodes}
    assert {"Button", "Card"} <= labels          # real components indexed
    assert "onClick" not in labels               # property defs excluded
    assert "hasPart" not in labels
    assert "variant" not in labels
    assert len(eng.node_embeddings) == len(eng.nodes)


# ---------------------------------------------------------------------------
# 2-model split: reasoning stages -> reasoning backend, fill -> on-device model
# ---------------------------------------------------------------------------

def test_no_reasoning_model_is_single_model(tmp_path, monkeypatch):
    """Without a reasoning model configured, the engine reuses one client/model (unchanged)."""
    monkeypatch.delenv("OGEN_REASONING_MODEL", raising=False)
    from ogen_stream.engine import OgenEngine

    eng = OgenEngine(openai_api_key="k", persistence_dir=str(tmp_path))
    assert eng.has_reasoning_model is False
    assert eng.reasoning_client is eng.client
    assert eng.reasoning_model == eng.model


def test_reasoning_model_distinct_and_dispatch(tmp_path, monkeypatch):
    """A configured reasoning model gets its own client; _complete(reasoning=True) routes to
    the reasoning backend while the default (fill) path stays on the on-device model."""
    monkeypatch.setenv("OGEN_REASONING_MODEL", "big-x")
    monkeypatch.setenv("OGEN_REASONING_BASE_URL", "http://example/v1")
    from ogen_stream.engine import OgenEngine

    eng = OgenEngine(openai_api_key="k", persistence_dir=str(tmp_path))
    assert eng.has_reasoning_model is True
    assert eng.reasoning_model == "big-x"
    # (under the test suite openai.OpenAI is mocked, so client identity isn't meaningful;
    #  the dispatch below is the behaviour that matters.)

    calls = []
    fake = type("R", (), {"choices": []})
    eng._create = lambda *a, **k: (calls.append("fill"), fake())[1]
    eng._create_reasoning = lambda *a, **k: (calls.append("reasoning"), fake())[1]
    eng._complete("s", "u", reasoning=True)
    eng._complete("s", "u")
    assert calls == ["reasoning", "fill"]
