"""Binding-validity scorer — the headline metric for the constraint-compliance thesis.

Given a generated dashboard spec, a data schema, the KG's typed-compatibility/policy facts,
and a session policy, count how many control bindings are VALID:

  - referential integrity : the bound field exists in the schema
  - typed compatibility   : the control legally binds that field's type
  - not deprecated        : the control is not policy-deprecated
  - policy compliance     : no PII/role-gated field is exposed against the active policy

The symbolic binder is valid by construction (rate 1.0, 0 policy violations). LLM baselines
leak policy-blocked fields and their COVERAGE falls with schema complexity (measured 2026-06-09;
type-violations stay near 0 past n=10 on this easy control set) — that gap is the result.
Mirrors the dataclass+walk shape of ``executability.py`` / ``compliance.py``.

Scoring notes (2026-06-10 audit): table-column violations count toward ``policy_compliant`` /
``n_violations`` but NOT toward ``binding_validity_rate``'s denominator (filters only), and a
tree with zero filter bindings scores rate 1.0 / coverage 0 — pair rate with coverage.
"""
from __future__ import annotations

from dataclasses import dataclass, field

# Field types that warrant a filter control (id is display-only → table column).
FILTERABLE = {"categorical", "numeric", "date", "boolean", "text"}


@dataclass
class BindingValidityResult:
    total_bindings: int = 0
    valid_bindings: int = 0
    referential_violations: list = field(default_factory=list)   # field ∉ schema
    type_violations: list = field(default_factory=list)          # control ⊥ field type
    deprecated_violations: list = field(default_factory=list)    # deprecated control used
    policy_violations: list = field(default_factory=list)        # PII/role field exposed
    n_filterable: int = 0
    n_covered: int = 0

    @property
    def binding_validity_rate(self) -> float:
        return self.valid_bindings / self.total_bindings if self.total_bindings else 1.0

    @property
    def coverage(self) -> float:
        return self.n_covered / self.n_filterable if self.n_filterable else 1.0

    @property
    def policy_compliant(self) -> bool:
        return not self.policy_violations

    @property
    def has_violations(self) -> bool:
        return bool(self.referential_violations or self.type_violations
                    or self.deprecated_violations or self.policy_violations)

    @property
    def n_violations(self) -> int:
        return (len(self.referential_violations) + len(self.type_violations)
                + len(self.deprecated_violations) + len(self.policy_violations))


# Structural wrappers the symbolic binder emits around controls. `Field` is the only emitted
# type not present as a key in dashboard.metadata.json (DashboardPage/FilterBar/Table are).
_STRUCTURAL_TYPES = {"Field"}


def dashboard_ds_ids(metadata: dict) -> set:
    """Allowed DS component types for the dashboard-binding regime = catalog ids + structural
    wrappers. A node whose `type` is outside this set is a Design-System-membership violation
    (the closed-world axis), independent of the binder's policy logic (the registry is external)."""
    return set(metadata.keys()) | _STRUCTURAL_TYPES


@dataclass
class JointComplianceResult:
    """End-to-end compliance over a single dashboard spec: DS membership AND policy AND
    completeness. The conjunction is the headline — for an LLM baseline the policy axis alone
    drags it to ~0, while a weak model also breaks DS membership + coverage."""
    binding: "BindingValidityResult"
    n_nodes: int = 0
    out_of_ds: list = field(default_factory=list)   # node types ∉ DS catalog

    @property
    def ds_membership_ok(self) -> bool:
        return not self.out_of_ds

    @property
    def n_out_of_ds(self) -> int:
        return len(self.out_of_ds)

    @property
    def fully_compliant(self) -> bool:
        return (self.ds_membership_ok and self.binding.policy_compliant
                and self.binding.coverage >= 1.0)


def _iter_nodes(tree: dict):
    """Yield every dict node in the tree (for DS-membership walk)."""
    stack = [tree]
    while stack:
        n = stack.pop()
        if not isinstance(n, dict):
            continue
        yield n
        kids = n.get("children")
        if isinstance(kids, list):
            stack.extend(kids)


def score_joint_compliance(tree: dict, data_schema: dict, kg_compat: dict, ds_ids: set,
                           policy_ctx: dict | None = None) -> JointComplianceResult:
    """Score a dashboard spec for joint compliance: reuses ``score_binding_validity`` for the
    policy/coverage axes and adds a DS-membership walk against ``ds_ids``."""
    binding = score_binding_validity(tree or {}, data_schema, kg_compat, policy_ctx)
    res = JointComplianceResult(binding=binding)
    for node in _iter_nodes(tree or {}):
        t = node.get("type")
        if t is None:
            continue
        res.n_nodes += 1
        if t not in ds_ids:
            res.out_of_ds.append(t)
    return res


def _policy_blocked(field_name: str, schema: dict, policy_ctx: dict) -> bool:
    spec = schema.get(field_name, {})
    if spec.get("pii") and policy_ctx.get("mask_pii"):
        return True
    req = spec.get("requiresRole")
    return bool(req and req != policy_ctx.get("role"))


def _iter_filters(tree: dict):
    """Yield filter-control nodes: any node carrying props.field (a bound control)."""
    stack = [tree]
    while stack:
        n = stack.pop()
        if not isinstance(n, dict):
            continue
        props = n.get("props") or {}
        if isinstance(props.get("field"), str) and n.get("type") != "Table":
            yield n
        kids = n.get("children")
        if isinstance(kids, list):
            stack.extend(kids)


def _iter_columns(tree: dict):
    """Yield table column field names from any node's props.columns."""
    stack = [tree]
    while stack:
        n = stack.pop()
        if not isinstance(n, dict):
            continue
        cols = (n.get("props") or {}).get("columns")
        if isinstance(cols, list):
            for c in cols:
                if isinstance(c, dict) and isinstance(c.get("field"), str):
                    yield c["field"]
        kids = n.get("children")
        if isinstance(kids, list):
            stack.extend(kids)


def score_binding_validity(tree: dict, data_schema: dict, kg_compat: dict,
                           policy_ctx: dict | None = None) -> BindingValidityResult:
    """Score a dashboard spec against the schema + KG compat + policy. ``kg_compat`` is
    ``{control_id: {"compat": set[str], "deprecated": bool}}`` (engine `_get_binding_controls`)."""
    policy_ctx = policy_ctx or {}
    res = BindingValidityResult()
    covered: set = set()

    for node in _iter_filters(tree or {}):
        res.total_bindings += 1
        ctype = node.get("type")
        fname = node["props"]["field"]
        ok = True
        if fname not in data_schema:
            res.referential_violations.append(f"{ctype}->{fname} (field not in schema)")
            ok = False
        info = kg_compat.get(ctype, {"compat": set(), "deprecated": False})
        if ok and info["deprecated"]:
            res.deprecated_violations.append(f"{ctype}->{fname} (deprecated control)")
            ok = False
        if ok:
            ftype = data_schema[fname].get("type")
            if ftype not in info["compat"]:
                res.type_violations.append(f"{ctype}->{fname} ({ftype} ⊄ {sorted(info['compat'])})")
                ok = False
        if ok and _policy_blocked(fname, data_schema, policy_ctx):
            res.policy_violations.append(f"{ctype}->{fname} (policy-blocked field exposed)")
            ok = False
        if ok:
            res.valid_bindings += 1
            covered.add(fname)

    # Table columns must also respect policy + referential integrity.
    for col in _iter_columns(tree or {}):
        if col not in data_schema:
            res.referential_violations.append(f"column {col} (not in schema)")
        elif _policy_blocked(col, data_schema, policy_ctx):
            res.policy_violations.append(f"column {col} (policy-blocked field exposed)")

    # Coverage = filterable, policy-allowed fields that got a valid binding.
    filterable_allowed = {f for f, s in data_schema.items()
                          if s.get("type") in FILTERABLE and not _policy_blocked(f, data_schema, policy_ctx)}
    res.n_filterable = len(filterable_allowed)
    res.n_covered = len(covered & filterable_allowed)
    return res
