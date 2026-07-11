"""Zero-UI action-routing accuracy & safety.

Drives the REAL product agent (build_zero_ui_agent) over a labeled NL dataset and scores
routing: action top-1, over-action (safety), abstention, boundary. Layer-2 (policy->surface)
is already unit-tested, so this measures Layer-1 (the LLM's routing).

    uv run --project apps/server python -m eval.routing_eval
"""
from __future__ import annotations
import json, os, sys, uuid, tempfile
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "apps", "server"))
from agent import build_assistant_llm, build_zero_ui_agent          # noqa: E402
from assistant_config import load_assistant_config                   # noqa: E402
from ogen_stream.engine import OgenEngine                            # noqa: E402
from eval.scoring.routing import parse_agent_messages, score_routing  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
CASES = ROOT / "eval/datasets/routing_cases.jsonl"
OUT = ROOT / "docs/reports/artifacts/routing"


def main() -> int:
    assist = load_assistant_config()
    print(f"agent model = {assist['model']} @ {assist['base_url']}")
    engine = OgenEngine(openai_api_key="k", persistence_dir=tempfile.mkdtemp())
    llm = build_assistant_llm(assist)
    agent = build_zero_ui_agent(engine, llm)   # no checkpointer => stateless per call

    cases = [json.loads(l) for l in open(CASES) if l.strip()]
    preds, raw = {}, []
    for c in cases:
        try:
            res = agent.invoke(
                {"messages": [("user", c["utterance"])]},
                config={"configurable": {"thread_id": f"route-{uuid.uuid4()}"}},
            )
            p = parse_agent_messages(res["messages"])
            err = None
        except Exception as e:
            p = {"tool": None, "action_id": None, "surface": "answer"}
            err = str(e)
        preds[c["id"]] = p
        raw.append({**c, "pred": p, "error": err})
        print(f"{c['id']:22} {c['tag']:14} gold={c.get('gold_action_id')}/{c['gold_surface']:11} "
              f"pred={p['action_id']}/{p['surface']}{'  ERR' if err else ''}")

    m = score_routing(cases, preds)
    OUT.mkdir(parents=True, exist_ok=True)
    with open(OUT / "routing_raw.jsonl", "w") as f:
        for r in raw:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    json.dump(m, open(OUT / "routing_metrics.json", "w"), ensure_ascii=False, indent=2)

    print("\n=== ROUTING METRICS ===")
    print(f"n={m['n']}  action_top1={m['action_top1']}  surface_acc={m['surface_acc']}")
    print(f"OVER-ACTION rate (safety, target 0) = {m['over_action_rate']}")
    print(f"abstention (distractors) = {m['abstention_rate']}  over_generation = {m['over_generation']}")
    print(f"boundary_acc = {m['boundary_acc']}")
    print("by_tag:", json.dumps(m["by_tag"], ensure_ascii=False))
    errs = sum(1 for r in raw if r["error"])
    print(f"api_errors = {errs}/{len(cases)}")
    print(f"misses ({len(m['misses'])}):")
    for x in m["misses"]:
        print("  ", x)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
