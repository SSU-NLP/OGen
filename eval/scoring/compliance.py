"""Compliance scoring — the headline, automatic metric.

Scores a generated UI-spec tree against a DesignSystem oracle:

- **membership**: every node's ``type`` is in the DS catalog (closed-world).
- **prop schema**: each node's ``props`` validates against the component's
  (converted) Draft7 schema — only counted for components that *have* a schema.
- **structural (hasPart)**: each parent->child edge is legal per the KG, reported
  **separately** (not folded into the headline valid-spec rate, per the plan).

The membership + schema logic mirrors ``OgenEngine._validate_ui_tree`` but returns
structured counts (node-level rates) and uses the shared schema conversion already
applied when building ``DesignSystem.schema_map``.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from jsonschema import Draft7Validator

from ogen_stream.engine import FALLBACK_COMPONENT_ID

from ..ds import DesignSystem


@dataclass
class ComplianceResult:
    total_nodes: int = 0
    membership_valid_nodes: int = 0       # nodes whose type is in the catalog (Fallback counts: it renders)
    fallback_nodes: int = 0               # of those, the reserved Fallback placeholder (degraded coverage)
    schema_checked_nodes: int = 0         # nodes whose type has a schema
    schema_valid_nodes: int = 0           # of those, props validate
    structural_edges: int = 0             # parent->child edges where parent has a hasPart set
    structural_valid_edges: int = 0
    membership_errors: list[str] = field(default_factory=list)
    schema_errors: list[str] = field(default_factory=list)
    structural_errors: list[str] = field(default_factory=list)

    @property
    def valid_spec(self) -> bool:
        """Headline: 100% catalog-compliant (membership + present-schema props).
        Structural (hasPart) is reported separately and not folded in here."""
        return not self.membership_errors and not self.schema_errors

    @property
    def membership_rate(self) -> float:
        return self.membership_valid_nodes / self.total_nodes if self.total_nodes else 0.0

    @property
    def schema_rate(self) -> float:
        return self.schema_valid_nodes / self.schema_checked_nodes if self.schema_checked_nodes else 1.0

    @property
    def structural_rate(self) -> float:
        return self.structural_valid_edges / self.structural_edges if self.structural_edges else 1.0


def score_compliance(tree: dict, ds: DesignSystem) -> ComplianceResult:
    res = ComplianceResult()
    _walk(tree, ds, "root", res)
    return res


def _walk(node, ds: DesignSystem, path: str, res: ComplianceResult) -> None:
    if not isinstance(node, dict):
        res.membership_errors.append(f"{path}: node is not an object")
        return

    res.total_nodes += 1
    node_type = node.get("type")

    if not isinstance(node_type, str):
        res.membership_errors.append(f"{path}: 'type' must be a string")
        return

    if node_type == FALLBACK_COMPONENT_ID:
        # The engine's closed-world safety net: renderable (so membership-valid) but
        # a degraded stand-in for a component the retrieval could not supply.
        res.membership_valid_nodes += 1
        res.fallback_nodes += 1
    elif node_type in ds.allowed_ids:
        res.membership_valid_nodes += 1
    else:
        res.membership_errors.append(
            f"{path}: component '{node_type}' is not in the catalog"
        )

    props = node.get("props")
    if isinstance(props, dict) and node_type in ds.schema_map:
        res.schema_checked_nodes += 1
        errors = list(Draft7Validator(ds.schema_map[node_type]).iter_errors(props))
        if errors:
            for err in errors:
                loc = ".".join(str(x) for x in err.path) if err.path else "props"
                res.schema_errors.append(f"{path}: schema violation at {loc}: {err.message}")
        else:
            res.schema_valid_nodes += 1

    children = node.get("children") or []
    if isinstance(children, list):
        legal = ds.haspart.get(node_type)
        for i, child in enumerate(children):
            if legal is not None and isinstance(child, dict):
                res.structural_edges += 1
                ctype = child.get("type")
                if ctype in legal:
                    res.structural_valid_edges += 1
                else:
                    res.structural_errors.append(
                        f"{path}.children[{i}]: '{ctype}' is not a legal part of '{node_type}'"
                    )
            _walk(child, ds, f"{path}.children[{i}]", res)
