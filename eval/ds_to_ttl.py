"""Convert a design-system metadata dict (design-studio.metadata.json shape) into the
TTL the engine ingests, so the Ogen condition (C1) runs on *exactly* the same catalog
the oracle scores against.

Mirrors the frontend TTL generator's RDF conventions:
  user:<id> a ogen:<Category> ; rdfs:label ; rdfs:comment ; ogen:keywords ;
            ogen:propSchema "<escaped json>"^^xsd:string ; ogen:hasPart user:<child> , ...
"""
from __future__ import annotations

import json


def _esc(s: str) -> str:
    return (
        s.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
    )


def metadata_to_ttl(metadata: dict) -> str:
    lines = [
        "@prefix user: <http://myapp.com/ui/> .",
        "@prefix ogen: <http://ogen.ai/ontology/> .",
        "@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .",
        "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .",
        "",
    ]
    for cid, m in metadata.items():
        if not isinstance(m, dict):
            continue
        category = m.get("category") or "Atom"
        triples = [f"user:{cid} a ogen:{category}"]
        if m.get("label"):
            triples.append(f'rdfs:label "{_esc(str(m["label"]))}"')
        if m.get("comment"):
            triples.append(f'rdfs:comment "{_esc(str(m["comment"]))}"')
        kw = m.get("keywords")
        if isinstance(kw, list) and kw:
            triples.append(f'ogen:keywords "{_esc(", ".join(map(str, kw)))}"')
        ps = m.get("propSchema")
        if isinstance(ps, dict) and ps:
            triples.append(
                f'ogen:propSchema "{_esc(json.dumps(ps, ensure_ascii=False))}"^^xsd:string'
            )
        hp = m.get("hasPart")
        if isinstance(hp, list):
            parts = [c for c in hp if isinstance(c, str)]
            if parts:
                triples.append("ogen:hasPart " + " , ".join(f"user:{c}" for c in parts))
        if m.get("selfContained") is True:
            triples.append("ogen:selfContained true")
        # Typed-compatibility for data binding: which field types this control may bind.
        # Comma-joined string (like keywords) so the generic ?p ?o reader surfaces one value.
        cft = m.get("compatibleFieldType")
        if isinstance(cft, list) and cft:
            triples.append(f'ogen:compatibleFieldType "{_esc(", ".join(map(str, cft)))}"')
        # Policy-as-data: a deprecated control is never selected by the symbolic binder.
        if m.get("deprecated") is True:
            triples.append("ogen:deprecated true")
        # Semantic group (flowbite dist folder taxonomy): classification only — the
        # engine never assembles by it (that's hasPart); used for browsing/retrieval.
        if m.get("group"):
            triples.append(f'ogen:inCategory "{_esc(str(m["group"]))}"')
        # Explicit structural role (e.g. "Container" for layout primitives) — rule 1 of
        # the engine's _derive_role, so primitives may hold children by construction.
        if m.get("uiRole"):
            triples.append(f"ogen:uiRole ogen:{m['uiRole']}Role")
        # Layout blueprint (design knowledge): JSON literal like propSchema. The engine
        # expands it deterministically into the composition skeleton.
        layout = m.get("layout")
        if isinstance(layout, dict) and layout:
            triples.append(
                f'ogen:layout "{_esc(json.dumps(layout, ensure_ascii=False))}"^^xsd:string'
            )
        # Item template (composite internal structure): JSON literal, same format as layout.
        # The engine expands it wherever the composite is placed, so a small model only fills
        # the repeated items' content (nav labels, table cells) — structure is deterministic.
        item_template = m.get("itemTemplate")
        if isinstance(item_template, dict) and item_template:
            triples.append(
                f'ogen:itemTemplate "{_esc(json.dumps(item_template, ensure_ascii=False))}"^^xsd:string'
            )
        lines.append(" ;\n    ".join(triples) + " .")
    return "\n".join(lines)
