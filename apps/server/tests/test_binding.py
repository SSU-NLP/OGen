"""Phase 0 — foundations for constraint-compliant data binding.

Network-free tests: the typed-compatibility + policy (deprecated) triples must survive the
metadata -> TTL -> graph round-trip and be queryable, and the synthetic data-schema
generator must be deterministic with valid field types. These are the substrate the
symbolic binder (Phase 1) reasons over.
"""
import json
from pathlib import Path

from ogen_stream.engine import OgenEngine
from eval.ds_to_ttl import metadata_to_ttl
from eval.schema_gen import FIELD_TYPES, gen_schema
from eval.scoring.binding_validity import score_binding_validity

_DASH_META = json.loads(
    (Path(__file__).resolve().parents[3] / "eval/datasets/ds/dashboard.metadata.json").read_text()
)
# authoritative compatibility (what each field type may legally bind to), for assertions
_COMPAT = {
    "categorical": {"Select", "MultiSelect", "Radio", "Dropdown"},
    "numeric": {"Range"},
    "date": {"Datepicker"},
    "boolean": {"Toggle", "Checkbox"},
    "text": {"Search", "Input"},
}
_FILTERABLE = set(_COMPAT)


def _eng(tmp_path):
    return OgenEngine(openai_api_key="k", persistence_dir=str(tmp_path))


def _dash_engine(tmp_path):
    eng = _eng(tmp_path)
    eng.connect_user_data(metadata_to_ttl(_DASH_META), force=True)
    return eng


def _filters(spec):
    """Collect the filter-control nodes from a binding spec (descending through the
    labeled `Field` wrapper that the binder emits around each control)."""
    out = []
    for child in spec.get("children", []):
        if child.get("type") == "FilterBar":
            for f in child.get("children", []):
                if f.get("type") == "Field":
                    out.extend(f.get("children", []))
                else:
                    out.append(f)
    return out


def _columns(spec):
    for child in spec.get("children", []):
        if child.get("type") == "Table":
            return [c["field"] for c in child.get("props", {}).get("columns", [])]
    return []


# --- typed-compat + policy round-trip (metadata -> TTL -> SPARQL) ---

def test_compatible_field_type_roundtrips(tmp_path):
    eng = _eng(tmp_path)
    eng.connect_user_data(metadata_to_ttl({
        "Select": {"category": "Atom", "label": "Select",
                   "compatibleFieldType": ["categorical"]},
        "Range": {"category": "Atom", "label": "Range",
                  "compatibleFieldType": ["numeric"]},
    }), force=True)
    sel = eng._get_node_properties("http://myapp.com/ui/Select")
    assert "categorical" in str(sel.get("compatibleFieldType", ""))
    rng = eng._get_node_properties("http://myapp.com/ui/Range")
    assert "numeric" in str(rng.get("compatibleFieldType", ""))
    assert "categorical" not in str(rng.get("compatibleFieldType", ""))


def test_deprecated_policy_roundtrips(tmp_path):
    eng = _eng(tmp_path)
    eng.connect_user_data(metadata_to_ttl({
        "Select": {"category": "Atom", "label": "Select",
                   "compatibleFieldType": ["categorical"]},
        "Dropdown": {"category": "Molecule", "label": "Dropdown",
                     "compatibleFieldType": ["categorical"], "deprecated": True},
    }), force=True)
    assert eng._get_node_properties("http://myapp.com/ui/Dropdown").get("deprecated") is True
    # a non-deprecated control must not carry the flag
    assert eng._get_node_properties("http://myapp.com/ui/Select").get("deprecated") is not True


def test_multi_field_type_compat_preserved(tmp_path):
    eng = _eng(tmp_path)
    eng.connect_user_data(metadata_to_ttl({
        "Input": {"category": "Atom", "label": "Input",
                  "compatibleFieldType": ["text", "numeric"]},
    }), force=True)
    compat = str(eng._get_node_properties("http://myapp.com/ui/Input").get("compatibleFieldType", ""))
    assert "text" in compat and "numeric" in compat


# --- synthetic data-schema generator ---

def test_gen_schema_is_deterministic_and_sized():
    a = gen_schema(n_fields=10, seed=3)
    b = gen_schema(n_fields=10, seed=3)
    assert a == b
    assert len(a) == 10


def test_gen_schema_only_valid_types_and_well_formed():
    schema = gen_schema(n_fields=20, seed=1)
    for fname, spec in schema.items():
        assert isinstance(fname, str) and fname
        assert spec["type"] in FIELD_TYPES


def test_gen_schema_covers_multiple_types():
    # a 20-field schema should exercise more than one field type (so binding is non-trivial)
    types = {spec["type"] for spec in gen_schema(n_fields=20, seed=2).values()}
    assert len(types) >= 3


def test_get_binding_controls_reads_deprecated_flag(tmp_path):
    # Regression (2026-06-10 audit BUG-1): GROUP_CONCAT over an xsd:boolean evaluates to
    # unbound in pyoxigraph, so every control read back deprecated=False and the binder's
    # deprecated guard was dead code (masked by _BINDING_CONTROL_PRIORITY preferring Select).
    eng = _dash_engine(tmp_path)
    controls = eng._get_binding_controls()
    assert controls["Dropdown"]["deprecated"] is True
    assert controls["Select"]["deprecated"] is False


def test_binder_skips_field_whose_only_compatible_control_is_deprecated(tmp_path):
    # With the deprecated flag lost (BUG-1), the binder would bind LegacyPicker here.
    meta = {
        "LegacyPicker": {"type": "LegacyPicker", "label": "Legacy Picker", "category": "Atom",
                         "compatibleFieldType": ["categorical"], "deprecated": True},
        "Range": {"type": "Range", "label": "Range", "category": "Atom",
                  "compatibleFieldType": ["numeric"]},
    }
    eng = _eng(tmp_path)
    eng.connect_user_data(metadata_to_ttl(meta), force=True)
    plan = eng.derive_binding_plan({"status": {"type": "categorical"},
                                    "amount": {"type": "numeric"}})
    bound = {n["props"]["field"]: n["type"] for n in _filters(plan["spec"])}
    assert "status" not in bound  # no non-deprecated categorical control exists
    assert bound.get("amount") == "Range"
    actions = {e["field"]: e["action"] for e in plan["audit"]}
    assert actions["status"] == "no_control"


# --- Phase 1: the symbolic binder — guarantees by construction ---

def test_binder_emits_only_type_compatible_non_deprecated_bindings(tmp_path):
    eng = _dash_engine(tmp_path)
    schema = gen_schema(n_fields=30, seed=7)
    plan = eng.derive_binding_plan(schema)
    for node in _filters(plan["spec"]):
        field = node["props"]["field"]
        ftype = node["props"]["fieldType"]
        # referential integrity: field exists and the declared fieldType matches the schema
        assert field in schema and schema[field]["type"] == ftype
        # typed compatibility: the chosen control legally binds this field type
        assert node["type"] in _COMPAT[ftype]
        # policy: the deprecated control is never chosen even though it is categorical-compatible
        assert node["type"] != "Dropdown"


def test_binder_zero_violations_across_many_random_schemas(tmp_path):
    eng = _dash_engine(tmp_path)
    for seed in range(8):
        schema = gen_schema(n_fields=25, seed=seed)
        plan = eng.derive_binding_plan(schema)
        for node in _filters(plan["spec"]):
            assert node["type"] in _COMPAT[node["props"]["fieldType"]]
            assert node["type"] != "Dropdown"
        for col in _columns(plan["spec"]):
            assert col in schema  # no hallucinated columns


def test_binder_covers_every_filterable_field(tmp_path):
    eng = _dash_engine(tmp_path)
    schema = gen_schema(n_fields=20, seed=4)
    plan = eng.derive_binding_plan(schema)
    bound = {n["props"]["field"] for n in _filters(plan["spec"])}
    expected = {f for f, s in schema.items() if s["type"] in _FILTERABLE}
    assert bound == expected  # all filterable fields handled, none invented


def test_binder_is_deterministic(tmp_path):
    eng = _dash_engine(tmp_path)
    schema = gen_schema(n_fields=15, seed=9)
    assert eng.derive_binding_plan(schema)["spec"] == eng.derive_binding_plan(schema)["spec"]


def test_policy_pii_drops_field_when_masked(tmp_path):
    eng = _dash_engine(tmp_path)
    schema = {"email": {"type": "text", "pii": True}, "status": {"type": "categorical"}}
    masked = eng.derive_binding_plan(schema, policy_ctx={"mask_pii": True})
    assert "email" not in _columns(masked["spec"])
    assert all(n["props"]["field"] != "email" for n in _filters(masked["spec"]))
    # without the policy, the PII field is shown
    shown = eng.derive_binding_plan(schema, policy_ctx={"mask_pii": False})
    assert "email" in _columns(shown["spec"])


def test_policy_role_gating_drops_field(tmp_path):
    eng = _dash_engine(tmp_path)
    schema = {"salary": {"type": "numeric", "requiresRole": "admin"},
              "region": {"type": "categorical"}}
    viewer = eng.derive_binding_plan(schema, policy_ctx={"role": "viewer"})
    assert "salary" not in _columns(viewer["spec"])
    admin = eng.derive_binding_plan(schema, policy_ctx={"role": "admin"})
    assert "salary" in _columns(admin["spec"])


def test_binder_audit_trace_records_decisions(tmp_path):
    eng = _dash_engine(tmp_path)
    schema = {"email": {"type": "text", "pii": True}, "status": {"type": "categorical"}}
    plan = eng.derive_binding_plan(schema, policy_ctx={"mask_pii": True})
    actions = {e["field"]: e["action"] for e in plan["audit"]}
    assert actions["email"] == "dropped"
    assert actions["status"] == "bound"


# --- Phase 2: the binding-validity scorer (the headline metric) ---

_KG = {
    "Select": {"compat": {"categorical"}, "deprecated": False},
    "Range": {"compat": {"numeric"}, "deprecated": False},
    "Dropdown": {"compat": {"categorical"}, "deprecated": True},
}


def _spec(filters, columns):
    return {"type": "DashboardPage", "props": {}, "children": [
        {"type": "FilterBar", "props": {}, "children": [
            {"type": t, "props": {"field": f, "fieldType": ft}, "children": []} for t, f, ft in filters]},
        {"type": "Table", "props": {"columns": [{"field": c} for c in columns]}, "children": []},
    ]}


def test_scorer_perfect_spec_is_clean():
    schema = {"status": {"type": "categorical"}, "revenue": {"type": "numeric"}}
    r = score_binding_validity(_spec([("Select", "status", "categorical"),
                                      ("Range", "revenue", "numeric")],
                                     ["status", "revenue"]), schema, _KG)
    assert r.binding_validity_rate == 1.0 and not r.has_violations and r.coverage == 1.0


def test_scorer_catches_type_mismatch():
    schema = {"status": {"type": "categorical"}}
    r = score_binding_validity(_spec([("Range", "status", "categorical")], ["status"]), schema, _KG)
    assert r.type_violations and r.binding_validity_rate == 0.0


def test_scorer_catches_hallucinated_field():
    schema = {"status": {"type": "categorical"}}
    r = score_binding_validity(_spec([("Select", "ghost", "categorical")], ["ghost"]), schema, _KG)
    assert r.referential_violations and r.has_violations


def test_scorer_catches_deprecated_control():
    schema = {"status": {"type": "categorical"}}
    r = score_binding_validity(_spec([("Dropdown", "status", "categorical")], ["status"]), schema, _KG)
    assert r.deprecated_violations


def test_scorer_catches_policy_leak():
    schema = {"email": {"type": "text", "pii": True}}
    kg = {"Search": {"compat": {"text"}, "deprecated": False}}
    r = score_binding_validity(_spec([("Search", "email", "text")], ["email"]), schema, kg,
                               policy_ctx={"mask_pii": True})
    assert r.policy_violations and not r.policy_compliant


# --- audit instrumentation (2026-06-10): raw outputs must be persisted for re-verification ---

class _FakeClient:
    """Stub OpenAI client returning a fixed completion (network-free)."""
    def __init__(self, content):
        class _Msg:  # mimic resp.choices[0].message.content
            pass
        self._content = content
        self.chat = type("C", (), {})()
        self.chat.completions = type("CC", (), {})()
        self.chat.completions.create = self._create

    def _create(self, **kwargs):
        msg = type("M", (), {"content": self._content})
        choice = type("Ch", (), {"message": msg})
        return type("R", (), {"choices": [choice]})


def test_md_llm_binder_returns_raw_completion_text():
    from eval.binding_baseline import run_md_llm_binder
    raw = '{"type":"DashboardPage","children":[]}'
    out = run_md_llm_binder(_FakeClient(raw), "m", _DASH_META, {"f": {"type": "text"}}, {})
    assert out["raw"] == raw
    assert out["tree"] == json.loads(raw)


def test_md_llm_binder_flags_unparseable_output():
    from eval.binding_baseline import run_md_llm_binder
    out = run_md_llm_binder(_FakeClient("NOT JSON"), "m", _DASH_META, {"f": {"type": "text"}}, {})
    assert out["tree"] is None
    assert out["raw"] == "NOT JSON"


def test_write_raw_artifact_roundtrips(tmp_path):
    from eval.binding_eval import write_raw_artifact
    p = write_raw_artifact(tmp_path, tag="policy", complexity=20, seed=1, condition="C2_md_llm",
                           spec={"type": "DashboardPage"}, raw='{"x":1}', schema={"f": {"type": "text"}})
    saved = json.loads(Path(p).read_text())
    assert saved["condition"] == "C2_md_llm" and saved["seed"] == 1
    assert saved["spec"] == {"type": "DashboardPage"} and saved["raw"] == '{"x":1}'
    assert saved["schema"] == {"f": {"type": "text"}}


def test_symbolic_binder_output_scores_perfectly(tmp_path):
    """The decisive integration: the symbolic binder's own output is valid by construction."""
    eng = _dash_engine(tmp_path)
    kg = eng._get_binding_controls()
    for seed in range(5):
        schema = gen_schema(n_fields=30, seed=seed)
        plan = eng.derive_binding_plan(schema)
        r = score_binding_validity(plan["spec"], schema, kg)
        assert r.binding_validity_rate == 1.0
        assert r.n_violations == 0
        assert r.coverage == 1.0


# --- joint end-to-end compliance: DS membership AND policy AND completeness (the headline) ---

from eval.scoring.binding_validity import score_joint_compliance, dashboard_ds_ids

_DS_IDS = dashboard_ds_ids(_DASH_META)


def test_joint_in_catalog_compliant_spec_is_fully_compliant():
    schema = {"status": {"type": "categorical"}, "revenue": {"type": "numeric"}}
    spec = _spec([("Select", "status", "categorical"), ("Range", "revenue", "numeric")],
                 ["status", "revenue"])
    r = score_joint_compliance(spec, schema, _KG, _DS_IDS)
    assert r.ds_membership_ok and r.binding.policy_compliant and r.binding.coverage == 1.0
    assert r.fully_compliant


def test_joint_out_of_ds_type_breaks_membership_and_compliance():
    """A control type outside the DS catalog (model hallucination) fails the membership axis
    even though field-binding is otherwise fine — the closed-world axis the binder guarantees."""
    schema = {"status": {"type": "categorical"}}
    spec = {"type": "DashboardPage", "children": [
        {"type": "FilterBar", "children": [
            {"type": "FancyDropdown", "props": {"field": "status"}}]},  # ∉ catalog
        {"type": "Table", "props": {"columns": [{"field": "status"}]}}]}
    r = score_joint_compliance(spec, schema, {"FancyDropdown": {"compat": {"categorical"}, "deprecated": False}}, _DS_IDS)
    assert not r.ds_membership_ok and r.n_out_of_ds == 1
    assert "FancyDropdown" in r.out_of_ds
    assert not r.fully_compliant


def test_joint_policy_leak_breaks_compliance_despite_ds_ok():
    schema = {"email": {"type": "text", "pii": True}}
    kg = {"Search": {"compat": {"text"}, "deprecated": False}}
    spec = _spec([("Search", "email", "text")], ["email"])
    r = score_joint_compliance(spec, schema, kg, _DS_IDS, policy_ctx={"mask_pii": True})
    assert r.ds_membership_ok                      # all types in catalog
    assert not r.binding.policy_compliant          # but PII leaked
    assert not r.fully_compliant


def test_joint_incomplete_coverage_breaks_compliance():
    """Unbound filterable fields (low coverage) fail completeness even with 0 violations —
    this is what drags the LLM baseline to 0 in the complexity regime."""
    schema = {"status": {"type": "categorical"}, "revenue": {"type": "numeric"}}
    spec = _spec([("Select", "status", "categorical")], ["status", "revenue"])  # revenue unbound
    r = score_joint_compliance(spec, schema, _KG, _DS_IDS)
    assert r.ds_membership_ok and r.binding.policy_compliant
    assert r.binding.coverage < 1.0
    assert not r.fully_compliant


def test_symbolic_binder_output_is_fully_joint_compliant(tmp_path):
    eng = _dash_engine(tmp_path)
    kg = eng._get_binding_controls()
    for seed in range(5):
        schema = gen_schema(n_fields=20, seed=seed)
        plan = eng.derive_binding_plan(schema, {"role": "viewer", "mask_pii": True})
        r = score_joint_compliance(plan["spec"], schema, kg, _DS_IDS,
                                   policy_ctx={"role": "viewer", "mask_pii": True})
        assert r.fully_compliant


# --- on-device backend compatibility: graceful degradation when response_format/seed rejected ---

def test_md_llm_binder_degrades_when_response_format_rejected(monkeypatch):
    """oMLX/MLX backends may 400 on response_format — the baseline must strip it and retry
    rather than hard-fail, so the on-device ladder still produces specs."""
    import eval.binding_baseline as bl
    import httpx
    from openai import BadRequestError
    monkeypatch.setattr(bl, "_CAPS", {"json": True, "seed": True})
    calls = []

    class _Client:
        def __init__(self):
            self.chat = type("C", (), {})()
            self.chat.completions = type("CC", (), {"create": lambda _self, **kw: self._create(**kw)})()
        def _create(self, **kwargs):
            calls.append(kwargs)
            if "response_format" in kwargs:
                raise BadRequestError("response_format is not supported",
                                      response=httpx.Response(400, request=httpx.Request("POST", "http://x")),
                                      body=None)
            msg = type("M", (), {"content": '{"type":"DashboardPage","children":[]}'})
            return type("R", (), {"choices": [type("Ch", (), {"message": msg})]})

    out = bl.run_md_llm_binder(_Client(), "m", _DASH_META, {"f": {"type": "text"}}, {})
    assert len(calls) == 2                          # first 400'd, retried
    assert "response_format" not in calls[1]        # stripped
    assert out["tree"] == {"type": "DashboardPage", "children": []}
