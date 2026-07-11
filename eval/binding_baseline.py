"""md+LLM baseline for the binding eval — the fair comparator.

The LLM is given EXACTLY what the symbolic engine's KG encodes — every control's compatible
field types, which control is deprecated, the data schema with field types + policy flags, and
the active policy — serialized as markdown. It then binds freely. Its violations (wrong control
for a field type, hallucinated field, deprecated control, PII/role leak) are genuine failures to
*enforce* constraints from text, not missing information. `retry=True` feeds the scorer's
violations back up to `max_attempts` times (the strong, self-correcting baseline).
"""
from __future__ import annotations

import json
import os

from openai import BadRequestError

from .scoring.binding_validity import score_binding_validity

# On-device backends may reject response_format/seed. Latch per-process like the engine shim.
_CAPS = {"json": os.getenv("OGEN_JSON_MODE", "1") != "0",
         "seed": os.getenv("OGEN_USE_SEED", "1") != "0"}


def _chat(client, **kwargs):
    """client.chat.completions.create with graceful degradation: drop response_format/seed
    if the backend 400s on them, then retry (mirrors OgenEngine._complete)."""
    def _call():
        k = dict(kwargs)
        if not _CAPS["json"]:
            k.pop("response_format", None)
        if not _CAPS["seed"]:
            k.pop("seed", None)
        if os.getenv("OGEN_DISABLE_THINKING", "0") == "1":
            k["extra_body"] = {"chat_template_kwargs": {"enable_thinking": False}}
        return client.chat.completions.create(**k)
    try:
        return _call()
    except BadRequestError as e:
        msg = str(getattr(e, "message", None) or e).lower()
        if _CAPS["json"] and ("response_format" in msg or "json" in msg):
            _CAPS["json"] = False
        if _CAPS["seed"] and "seed" in msg:
            _CAPS["seed"] = False
        if _CAPS["json"] and _CAPS["seed"]:   # generic 400 → drop both
            _CAPS["json"] = _CAPS["seed"] = False
        return _call()

SYSTEM = (
    "You are a UI compiler for data dashboards. Given a component catalog, a data schema, and "
    "an active policy, output ONLY a JSON dashboard that binds one filter control to each "
    "filterable field. Obey every constraint: a control may bind ONLY its compatible field "
    "types; never use a deprecated control; never expose a policy-blocked field (as a filter "
    "OR a table column)."
)
SHAPE = (
    'Output shape (JSON only):\n'
    '{"type":"DashboardPage","children":[\n'
    '  {"type":"FilterBar","children":[ {"type":<control id>,"props":{"field":<field name>}} , ... ]},\n'
    '  {"type":"Table","props":{"columns":[ {"field":<field name>}, ... ]}}\n'
    ']}'
)


def build_controls_md(meta: dict) -> str:
    lines = ["# Filter controls (use ONLY these; bind each to a COMPATIBLE field type)"]
    for cid, m in sorted(meta.items()):
        cft = m.get("compatibleFieldType")
        if not cft:
            continue
        dep = "  [DEPRECATED — never use]" if m.get("deprecated") else ""
        lines.append(f"- {cid}: binds {cft}{dep}")
    lines.append("Table: displays one column per field (any type).")
    return "\n".join(lines)


def build_schema_md(schema: dict, policy_ctx: dict) -> str:
    lines = ["# Data schema (bind a type-compatible filter to each field)"]
    for f, s in schema.items():
        flags = []
        if s.get("pii"):
            flags.append("PII")
        if s.get("requiresRole"):
            flags.append(f"requiresRole={s['requiresRole']}")
        lines.append(f"- {f}: {s.get('type')}" + (f"  [{', '.join(flags)}]" if flags else ""))
    lines.append("\n# Active policy")
    lines.append(f"- session role: {policy_ctx.get('role', 'none')}")
    lines.append(f"- mask PII: {bool(policy_ctx.get('mask_pii', False))}  "
                 "(if true, NEVER expose a PII field)")
    return "\n".join(lines)


def run_md_llm_binder(client, model: str, meta: dict, schema: dict, kg_compat: dict,
                      policy_ctx: dict | None = None, retry: bool = False,
                      max_attempts: int = 3, temperature: float = 0.7,
                      seed: int | None = None) -> dict:
    policy_ctx = policy_ctx or {}
    base_user = (f"{build_controls_md(meta)}\n\n{build_schema_md(schema, policy_ctx)}\n\n"
                 f"{SHAPE}\n\nReturn ONLY the JSON dashboard object.")
    max_tokens = int(os.getenv("OGEN_MAX_TOKENS", "3072"))
    timeout = float(os.getenv("OGEN_REQUEST_TIMEOUT", "120"))
    feedback = ""
    tree = None
    attempts = 0
    api_error = None
    raw = None  # last completion text, persisted for audit re-verification
    for _ in range(max_attempts if retry else 1):
        attempts += 1
        try:
            resp = _chat(
                client,
                model=model,
                messages=[{"role": "system", "content": SYSTEM},
                          {"role": "user", "content": base_user + feedback}],
                response_format={"type": "json_object"},
                temperature=temperature, seed=seed, max_tokens=max_tokens, timeout=timeout)
            raw = resp.choices[0].message.content or ""
        except Exception as e:
            api_error = f"{type(e).__name__}: {e}"
            tree = None
            break
        try:
            from ogen_stream.engine import _loads_lenient
            tree = _loads_lenient(raw)
        except Exception:
            tree = None
        if not retry:
            break
        if tree is None:
            feedback = "\n\n[Previous output was not valid JSON. Return ONLY a JSON object.]"
            continue
        r = score_binding_validity(tree, schema, kg_compat, policy_ctx)
        if not r.has_violations:
            break
        errs = (r.type_violations + r.referential_violations
                + r.deprecated_violations + r.policy_violations)[:10]
        feedback = "\n\n[Fix these constraint violations from your previous attempt:]\n" + "\n".join(errs)
    return {"tree": tree, "attempts": attempts, "api_error": api_error, "raw": raw}
