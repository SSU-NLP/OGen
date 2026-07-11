"""Design-system oracle loader.

Loads a design system from a metadata JSON (the same shape as
``apps/front/src/lib/design-studio.metadata.json``) and derives the artifacts the
scorers need:

- ``allowed_ids``  : the closed-world catalog (component-membership oracle)
- ``schema_map``   : id -> real Draft7 JSON Schema, via the *shared*
  ``ogen_stream.engine.propschema_to_jsonschema`` so eval scoring matches what the
  engine actually enforces (single source of truth)
- ``haspart``      : id -> set of legal child ids (structural oracle)

Keeping this off SPARQL/the heavy engine makes scoring fast and dependency-light;
a TTL-based design system can be exported to this JSON shape for DS-B/DS-C.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from ogen_stream.engine import propschema_to_jsonschema


@dataclass
class DesignSystem:
    name: str
    components: dict          # id -> raw metadata dict
    allowed_ids: set          # closed-world catalog
    schema_map: dict          # id -> Draft7 JSON Schema (converted)
    haspart: dict             # id -> set[str] of legal child ids

    @property
    def schema_coverage(self) -> float:
        """Fraction of components that declare a non-empty propSchema.

        Reported as a covariate: components without a schema are not prop-checked,
        so a high prop-validity number on a low-coverage DS means little.
        """
        if not self.components:
            return 0.0
        with_schema = sum(
            1
            for m in self.components.values()
            if isinstance(m.get("propSchema"), dict) and m["propSchema"]
        )
        return with_schema / len(self.components)


def load_design_system(metadata_path: str | Path, name: str | None = None) -> DesignSystem:
    path = Path(metadata_path)
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected a JSON object of component metadata")

    components = dict(data)
    allowed_ids = set(components.keys())
    schema_map: dict = {}
    haspart: dict = {}

    for cid, meta in components.items():
        if not isinstance(meta, dict):
            continue
        ps = meta.get("propSchema")
        if isinstance(ps, dict) and ps:
            schema_map[cid] = propschema_to_jsonschema(ps)
        hp = meta.get("hasPart")
        if isinstance(hp, list):
            haspart[cid] = {c for c in hp if isinstance(c, str)}

    return DesignSystem(
        name=name or path.stem,
        components=components,
        allowed_ids=allowed_ids,
        schema_map=schema_map,
        haspart=haspart,
    )
