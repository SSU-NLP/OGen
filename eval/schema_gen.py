"""Synthetic data-schema generator for the constraint-compliant binding eval.

A *data schema* is the structured input a dashboard must bind to. Each field has a closed
field-type; the symbolic binder (engine) must select a type-compatible, policy-allowed
control for each field. The generator produces deterministic schemas of a given size so we
can sweep complexity (#fields) and watch md+LLM/md+RAG binding-violation rate rise while the
symbolic engine stays at 0.

Schema shape (a dict, the Task.data_schema contract):
    {field_name: {"type": <FIELD_TYPE>, "aggregatable": bool, "pii": bool,
                  "requiresRole": <role|None>}}
"""
from __future__ import annotations

import random

# Closed field-type vocabulary (mirrors the controls' compatibleFieldType annotations).
FIELD_TYPES = ("categorical", "numeric", "date", "boolean", "text", "id")

# Plausible field-name stems per type, so generated schemas read like real datasets.
_STEMS = {
    "categorical": ["status", "category", "region", "plan", "segment", "tier", "channel",
                    "country", "department", "priority"],
    "numeric": ["amount", "revenue", "count", "score", "age", "quantity", "balance",
                "latency_ms", "rating", "discount"],
    "date": ["created_at", "updated_at", "signup_date", "due_date", "closed_at",
             "last_login", "renewal_date"],
    "boolean": ["is_active", "verified", "archived", "opted_in", "is_admin", "flagged"],
    "text": ["name", "description", "notes", "title", "comment", "address", "bio"],
    "id": ["id", "user_id", "order_id", "account_id", "ticket_id"],
}


def gen_schema(n_fields: int, seed: int = 0, type_mix: tuple[str, ...] = FIELD_TYPES) -> dict:
    """Deterministically generate a data schema of ``n_fields`` fields drawn from ``type_mix``.

    Field names are unique. ``aggregatable`` is set for numeric fields; ``pii``/``requiresRole``
    default off (policy flags are toggled per-experiment, not baked into the schema)."""
    rng = random.Random(seed)
    schema: dict = {}
    used: set = set()
    while len(schema) < n_fields:
        ftype = rng.choice(type_mix)
        stem = rng.choice(_STEMS[ftype])
        name = stem if stem not in used else f"{stem}_{len(schema)}"
        used.add(name)
        schema[name] = {
            "type": ftype,
            "aggregatable": ftype == "numeric",
            "pii": False,
            "requiresRole": None,
        }
    return schema
