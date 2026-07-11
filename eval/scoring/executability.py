"""Executability — the render-truthful metric: does the spec actually render?

The product guarantee is a renderable UI on the served component registry, not an
id-string that matches catalog metadata. A node renders iff:
  1. its ``type`` is a key in the real frontend registry (else → Fallback placeholder), AND
  2. its ``props`` validate against the component's schema (else a runtime prop error /
     degraded render).

This is the deterministic per-row metric (no browser). ``eval/render_check.py`` adds the
browser ground-truth (actual crash / DOM Fallback) on a sample. Mirrors the Fallback case
exactly: a node not in the registry is precisely what the engine's closed-world coercion
would turn into ``Fallback`` and what the real ``UIRenderer`` falls back to.
"""
from __future__ import annotations

from dataclasses import dataclass

from jsonschema import Draft7Validator

from ogen_stream.engine import FALLBACK_COMPONENT_ID


@dataclass
class ExecResult:
    total_nodes: int = 0
    renderable_nodes: int = 0          # type in registry AND props schema-valid
    fallback_nodes: int = 0            # type not in registry (would render as Fallback)
    schema_invalid_nodes: int = 0      # type in registry but props fail schema

    @property
    def executable(self) -> bool:
        """The whole spec renders with zero Fallback and zero prop-schema failures."""
        return self.total_nodes > 0 and self.renderable_nodes == self.total_nodes

    @property
    def render_rate(self) -> float:
        return self.renderable_nodes / self.total_nodes if self.total_nodes else 0.0


def executability(tree, registry_ids, schema_map: dict | None = None) -> ExecResult:
    """Score whether ``tree`` renders on the real registry. ``registry_ids`` = the set of
    ids that actually render (see ``eval/registry.load_registry_ids``). ``schema_map`` maps
    component id -> JSON Schema (optional; when absent, props are not schema-checked)."""
    res = ExecResult()
    schema_map = schema_map or {}
    _walk(tree, frozenset(registry_ids), schema_map, res)
    return res


def _walk(node, registry_ids, schema_map, res: ExecResult) -> None:
    if not isinstance(node, dict):
        # Stray non-object content is not renderable.
        res.total_nodes += 1
        res.fallback_nodes += 1
        return

    res.total_nodes += 1
    node_type = node.get("type")
    props = node.get("props")

    if not isinstance(node_type, str) or node_type == FALLBACK_COMPONENT_ID or node_type not in registry_ids:
        # Not a real registry component → renders as the Fallback placeholder.
        res.fallback_nodes += 1
    else:
        schema = schema_map.get(node_type)
        if schema and isinstance(props, dict) and list(Draft7Validator(schema).iter_errors(props)):
            res.schema_invalid_nodes += 1
        else:
            res.renderable_nodes += 1

    children = node.get("children") or []
    if isinstance(children, list):
        for c in children:
            _walk(c, registry_ids, schema_map, res)
