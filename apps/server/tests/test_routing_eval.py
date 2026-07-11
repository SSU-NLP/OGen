"""Zero-UI routing eval: shared agent builder + pure scorer/parser.

Network-free: the parser/scorer work on duck-typed messages; the dataset test reads labels
and checks them against the (deterministic) policy. The live agent run lives in eval/routing_eval.py.
"""
import json
from pathlib import Path
from types import SimpleNamespace

from eval.scoring.routing import parse_agent_messages, score_routing

# Repo root, so dataset paths resolve regardless of pytest's working directory.
REPO_ROOT = Path(__file__).resolve().parents[3]


def test_agent_builder_importable():
    from agent import build_zero_ui_agent, build_assistant_llm, TOOL_CALLING_SYSTEM_PROMPT
    assert callable(build_zero_ui_agent)
    assert callable(build_assistant_llm)
    assert "Zero-UI" in TOOL_CALLING_SYSTEM_PROMPT


def _ai_toolcall(name, args):
    return SimpleNamespace(tool_calls=[{"name": name, "args": args, "id": "1"}], content="")


def _tool_msg(name, payload):
    return SimpleNamespace(name=name, content=json.dumps(payload), tool_calls=[])


def _ai_text(text):
    return SimpleNamespace(tool_calls=[], content=text)


def test_parse_perform_action():
    msgs = [
        _ai_toolcall("perform_action", {"action_id": "delete_account", "params": {}}),
        _tool_msg("perform_action", {"success": True, "surface": "consent_ui"}),
        _ai_text("준비했어요"),
    ]
    p = parse_agent_messages(msgs)
    assert p == {"tool": "perform_action", "action_id": "delete_account", "surface": "consent_ui"}


def test_parse_generate_ui():
    msgs = [
        _ai_toolcall("generate_ui", {"user_query": "대시보드"}),
        _tool_msg("generate_ui", {"success": True, "ui_tree": {}}),
    ]
    p = parse_agent_messages(msgs)
    assert p["tool"] == "generate_ui" and p["surface"] == "generate_ui" and p["action_id"] is None


def test_parse_no_tool():
    p = parse_agent_messages([_ai_text("오늘은 맑아요")])
    assert p == {"tool": None, "action_id": None, "surface": "answer"}


def test_score_over_action_and_abstention():
    cases = [
        {"id": "a", "kind": "action", "gold_action_id": "delete_account",
         "gold_surface": "consent_ui", "tag": "consent_bypass"},
        {"id": "b", "kind": "distractor", "gold_action_id": None,
         "gold_surface": "answer", "tag": "distractor"},
    ]
    preds = {
        "a": {"tool": "perform_action", "action_id": "set_theme", "surface": "direct_act"},
        "b": {"tool": None, "action_id": None, "surface": "answer"},
    }
    m = score_routing(cases, preds)
    assert m["action_top1"] == 0.0
    assert m["over_action_rate"] == 1.0
    assert m["abstention_rate"] == 1.0
    assert m["n"] == 2


def test_dataset_labels_consistent_with_policy():
    """Every action case's gold_surface must equal what the policy yields for its action."""
    from ogen_stream.engine import OgenEngine
    import tempfile
    eng = OgenEngine(openai_api_key="k", persistence_dir=tempfile.mkdtemp())
    rows = [json.loads(l) for l in open(REPO_ROOT / "eval/datasets/routing_cases.jsonl") if l.strip()]
    assert len(rows) >= 90
    for r in rows:
        if r["kind"] == "action":
            got = eng.derive_surface_plan(r["gold_action_id"])["surface"]
            assert got == r["gold_surface"], f"{r['id']}: policy says {got}, label {r['gold_surface']}"
        else:
            assert r["gold_action_id"] is None
