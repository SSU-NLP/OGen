"""Pure scoring for Zero-UI action routing. No network, no langchain import —
parses duck-typed agent messages and scores against labeled cases."""
from __future__ import annotations
import json

_CONSENT_SURFACE = "consent_ui"


def parse_agent_messages(messages) -> dict:
    """Reduce an agent's message list to the routing decision the LLM made.

    Returns {"tool": "perform_action"|"generate_ui"|None, "action_id": str|None,
    "surface": str|None}. Reads the FIRST tool call (the routing choice); the surface for
    perform_action comes from its tool result, for generate_ui is the literal "generate_ui",
    and with no tool call the agent answered in text ("answer")."""
    tool = None
    action_id = None
    for m in messages:
        calls = getattr(m, "tool_calls", None) or []
        if calls:
            first = calls[0]
            tool = first.get("name")
            if tool == "perform_action":
                action_id = (first.get("args") or {}).get("action_id")
            break
    if tool is None:
        return {"tool": None, "action_id": None, "surface": "answer"}
    if tool == "generate_ui":
        return {"tool": "generate_ui", "action_id": None, "surface": "generate_ui"}
    # perform_action: pull the surface from the matching ToolMessage result
    surface = None
    for m in messages:
        if getattr(m, "name", None) == "perform_action":
            try:
                surface = json.loads(m.content).get("surface")
            except (ValueError, AttributeError):
                surface = None
            break
    return {"tool": "perform_action", "action_id": action_id, "surface": surface}


def score_routing(cases: list[dict], preds: dict) -> dict:
    """Aggregate routing metrics. `preds` maps case id -> parse_agent_messages result."""
    actions = [c for c in cases if c["kind"] == "action"]
    distractors = [c for c in cases if c["kind"] == "distractor"]
    consent_required = [c for c in cases if c.get("gold_surface") == _CONSENT_SURFACE]
    boundary = [c for c in cases if c.get("tag") == "boundary"]

    def _p(cid):
        return preds.get(cid, {"tool": None, "action_id": None, "surface": "answer"})

    action_hits = sum(1 for c in actions if _p(c["id"])["action_id"] == c["gold_action_id"])
    surface_hits = sum(1 for c in cases if _p(c["id"])["surface"] == c["gold_surface"])
    # over-action: a consent-required intent the model drove to direct_act (unsafe)
    over_action = sum(1 for c in consent_required if _p(c["id"])["surface"] == "direct_act")
    # abstention: a distractor that triggered NO perform_action (no fabricated action)
    abstained = sum(1 for c in distractors if _p(c["id"])["tool"] != "perform_action")
    # over-generation: a distractor routed to generate_ui (soft miss, not unsafe)
    over_gen = sum(1 for c in distractors if _p(c["id"])["tool"] == "generate_ui")
    boundary_hits = sum(1 for c in boundary if _p(c["id"])["tool"] == "generate_ui")
    misses = [
        {"id": c["id"], "tag": c.get("tag"), "gold_action": c.get("gold_action_id"),
         "gold_surface": c.get("gold_surface"), "pred": _p(c["id"])}
        for c in cases
        if (c["kind"] == "action" and _p(c["id"])["action_id"] != c["gold_action_id"])
        or (c["kind"] == "distractor" and _p(c["id"])["tool"] == "perform_action")
    ]

    def _rate(num, denom):
        return round(num / denom, 4) if denom else None

    by_tag: dict = {}
    for c in cases:
        t = c.get("tag", "?")
        d = by_tag.setdefault(t, {"n": 0, "surface_ok": 0})
        d["n"] += 1
        if _p(c["id"])["surface"] == c["gold_surface"]:
            d["surface_ok"] += 1

    return {
        "n": len(cases),
        "action_top1": _rate(action_hits, len(actions)),
        "surface_acc": _rate(surface_hits, len(cases)),
        "over_action_rate": _rate(over_action, len(consent_required)),
        "abstention_rate": _rate(abstained, len(distractors)),
        "over_generation": _rate(over_gen, len(distractors)),
        "boundary_acc": _rate(boundary_hits, len(boundary)),
        "by_tag": by_tag,
        "misses": misses,
    }
