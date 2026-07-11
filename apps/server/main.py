from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, SecretStr
from typing import Any, cast
from dotenv import load_dotenv
import os
import json
import uvicorn
from sse_starlette.sse import EventSourceResponse
from sse_starlette.event import ServerSentEvent
from langchain_openai import ChatOpenAI
from langchain.agents import create_agent
from langgraph.checkpoint.memory import InMemorySaver
from ogen_stream.engine import OgenEngine
from ogen_stream.ui_generator import UIGenerationPipeline
from ogen_stream.tools import create_langchain_tool, create_action_tool
from assistant_config import load_assistant_config
from agent import build_assistant_llm, build_zero_ui_agent
from ogen_stream.stream import StreamEventType

# Repo root on path so the Arena demo can reuse the eval harness (binder baseline, scorer,
# catalog, DS loader) without duplicating it into the server.
import sys
_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)
from eval.ds_to_ttl import metadata_to_ttl
from eval.ds import load_design_system
from eval.dataset import Task
from eval.runners.catalog_runner import run_catalog
from eval.binding_baseline import run_md_llm_binder
from eval.scoring.binding_validity import score_binding_validity

# load .env
load_dotenv()

app = FastAPI(title="Ogen AI Engine API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# engine initialization (server start)
# ontology is loaded automatically inside the library
API_KEY = os.getenv("OPENAI_API_KEY")
BASE_URL = os.getenv("OPENAI_BASE_URL")

if not API_KEY:
    raise ValueError("OPENAI_API_KEY가 .env 파일에 설정되지 않았습니다.")

try:
    # The big assistant model (assistant.config.json / ASSISTANT_* env, falling back to
    # OPENAI_*/OGEN_MODEL) also serves the engine's REASONING stages (analyze/anchor/prune)
    # — the 2-model split. The on-device OGEN_MODEL keeps the FILL stage. Toggle the split
    # off for A/B with OGEN_REASONING_SPLIT=0.
    _assist = load_assistant_config()
    print(f"🤖 Assistant / reasoning model: {_assist['model']} @ {_assist['base_url']} "
          f"(source: {_assist['source']})")
    _split = os.getenv("OGEN_REASONING_SPLIT", "1") != "0"

    # engine initialization (ontology loaded, user data received via API)
    engine = OgenEngine(
        openai_api_key=API_KEY,
        openai_base_url=BASE_URL,
        persistence_dir=os.path.join(os.path.dirname(__file__), "ogen_data"),
        reasoning_model=_assist["model"] if _split else None,
        reasoning_api_key=_assist["api_key"] if _split else None,
        reasoning_base_url=_assist["base_url"] if _split else None,
    )
    print(f"✅ Ogen Engine initialized (Ontology loaded; reasoning-split={_split}).")

    # Agent construction lives in agent.py so the eval harness (eval/routing_eval.py) builds the
    # EXACT same agent — the measurement can't drift from the product. In-memory checkpointer
    # gives multi-turn memory keyed by thread_id (dev-scoped: cleared on restart).
    llm = build_assistant_llm(_assist)
    checkpointer = InMemorySaver()
    agent = build_zero_ui_agent(engine, llm, checkpointer=checkpointer)

    print("✅ Langgraph Agent initialized successfully.")
except Exception as e:
    print(f"❌ Failed to initialize engine/agent: {e}")
    raise e


# --- Arena demo setup: a dedicated symbolic-binder engine + reusable DS objects ---
_DASH_META = json.load(open(os.path.join(_REPO_ROOT, "eval/datasets/ds/dashboard.metadata.json")))
_FLOWBITE_META_PATH = os.path.join(_REPO_ROOT, "eval/datasets/ds/flowbite-real.metadata.json")

# Isolated binder engine, preloaded with the dashboard design system (compat + policy triples).
binding_engine = OgenEngine(
    openai_api_key=API_KEY, openai_base_url=BASE_URL,
    persistence_dir=os.path.join(os.path.dirname(__file__), "ogen_data_binding"),
)
binding_engine.connect_user_data(metadata_to_ttl(_DASH_META), force=True)
_KG_COMPAT = binding_engine._get_binding_controls()
print("✅ Binding engine ready (dashboard DS).")

# General-tab Ogen runs the normal engine over flowbite-real (the registry the Arena panels
# render against), so force-load it for the demo.
engine.connect_user_data(metadata_to_ttl(json.load(open(_FLOWBITE_META_PATH))), force=True)
_FLOWBITE_DS = load_design_system(_FLOWBITE_META_PATH, "flowbite-real")
print("✅ Arena general-tab DS ready (flowbite-real).")


class UIRequest(BaseModel):
    query: str
    context: str = "default"


class ChatRequest(BaseModel):
    message: str
    context: str = "default"
    thread_id: str | None = None


class ConnectRequest(BaseModel):
    ttl_content: str
    base_iri: str = "http://myapp.com/ui/"
    force: bool = False


@app.post("/generate-ui")
def generate_ui(request: UIRequest):
    """
    [Flow]
    User Request -> FastAPI -> OgenEngine (Search -> Prompt -> LLM) -> JSON Response
    """
    print(f"📩 Received Query: {request.query}")

    try:
        result = engine.reason(request.query, context_mode=request.context)

        if "error" in result:
            raise HTTPException(status_code=404, detail=result["error"])

        return result

    except Exception as e:
        print(f"🔥 Internal Error: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))


# --- 4. Connection status API ---
@app.get("/api/connect/status")
async def check_connection_status():
    """
    Check connection status (already connected)

    Returns:
        dict: {
            "connected": bool,
            "node_count": int,
            "design_system_loaded": bool
        }
    """
    try:
        is_connected = engine.is_user_data_loaded()
        node_count = len(engine.nodes) if is_connected else 0

        return {
            "connected": is_connected,
            "node_count": node_count,
            "design_system_loaded": is_connected,
        }
    except Exception as e:
        return {
            "connected": False,
            "node_count": 0,
            "design_system_loaded": False,
            "error": str(e),
        }


@app.post("/api/connect")
async def connect_knowledge_graph(request: ConnectRequest):
    """
    Connect knowledge graph from frontend to backend

    Returns:
        dict: {
            "status": "success" | "already_connected",
            "node_count": int,
            "message": str
        }
    """

    try:
        result = engine.connect_user_data(
            ttl_string=request.ttl_content,
            base_iri=request.base_iri,
            force=request.force,
        )
        return result

    except ValueError as e:
        print(f"❌ Connect Error: {str(e)}")

        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        print(f"🔥 Internal Error: {str(e)}")

        raise HTTPException(status_code=500, detail=str(e))


# --- 5. Arena demo API (pairwise Ogen vs live md+LLM baseline) ---
class ArenaUIRequest(BaseModel):
    query: str


class ArenaBindingRequest(BaseModel):
    data_schema: dict
    policy_ctx: dict | None = None


class ArenaScoreRequest(BaseModel):
    spec: dict | None = None
    data_schema: dict
    policy_ctx: dict | None = None


@app.post("/arena/ui")
def arena_ui(req: ArenaUIRequest):
    """Ogen, general tab: closed-world engine.reason over flowbite-real."""
    try:
        result = engine.reason(req.query)
        return {"spec": result.get("generated_spec"), "error": result.get("error")}
    except Exception as e:
        return {"spec": None, "error": str(e)}


@app.post("/arena/baseline-ui")
def arena_baseline_ui(req: ArenaUIRequest):
    """Baseline, general tab: live md+LLM over the whole catalog."""
    try:
        task = Task(id="arena", screen="", prompt=req.query, gold_capabilities=[])
        out = run_catalog(engine.client, engine.model, _FLOWBITE_DS, task, temperature=0.7)
        return {"spec": out.get("tree"), "error": out.get("api_error")}
    except Exception as e:
        return {"spec": None, "error": str(e)}


@app.post("/arena/binding")
def arena_binding(req: ArenaBindingRequest):
    """Ogen, compliance tab: symbolic binder — valid + policy-compliant by construction."""
    try:
        plan = binding_engine.derive_binding_plan(req.data_schema, req.policy_ctx)
        return {"spec": plan["spec"], "audit": plan["audit"]}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/arena/baseline-binding")
def arena_baseline_binding(req: ArenaBindingRequest):
    """Baseline, compliance tab: live md+LLM binder (given the same compat+policy as text)."""
    try:
        out = run_md_llm_binder(engine.client, engine.model, _DASH_META, req.data_schema,
                                _KG_COMPAT, req.policy_ctx, retry=False, temperature=0.7)
        return {"spec": out.get("tree"), "error": out.get("api_error")}
    except Exception as e:
        return {"spec": None, "error": str(e)}


@app.post("/arena/score")
def arena_score(req: ArenaScoreRequest):
    """Authoritative binding/policy scoring (same scorer as the eval) for both panels."""
    r = score_binding_validity(req.spec or {}, req.data_schema, _KG_COMPAT, req.policy_ctx)
    violations = (r.type_violations + r.referential_violations
                  + r.deprecated_violations + r.policy_violations)
    return {"n_violations": r.n_violations, "policy_compliant": r.policy_compliant,
            "binding_validity_rate": round(r.binding_validity_rate, 3),
            "coverage": round(r.coverage, 3), "violations": violations,
            "policy_violations": r.policy_violations}


# --- 6. Human preference survey (simple append-only JSON-lines "db") ---
import time as _time

_SURVEY_DIR = os.path.join(os.path.dirname(__file__), "survey_data")
_SURVEY_FILE = os.path.join(_SURVEY_DIR, "votes.jsonl")


class SurveyVote(BaseModel):
    session_id: str
    participant: str | None = None  # human-entered name/number identifying the participant
    trial_id: str
    category: str               # "compliance" | "general"
    ogen_side: str              # "A" | "B" (which blind panel was Ogen)
    vote: str                   # "A" | "tie" | "B"
    request: str | None = None  # the natural-language task shown to the participant
    reason: str | None = None   # free-text "why did you choose this?"
    spec_a: dict | None = None  # the rendered Design A / Design B specs, so a response
    spec_b: dict | None = None  # detail page can re-render exactly what the participant saw
    id: str | None = None
    ts: float | None = None


@app.post("/survey/vote")
def survey_vote(v: SurveyVote):
    os.makedirs(_SURVEY_DIR, exist_ok=True)
    rec = v.model_dump()
    rec["id"] = rec.get("id") or os.urandom(8).hex()
    rec["ts"] = rec.get("ts") or _time.time()
    with open(_SURVEY_FILE, "a") as f:
        f.write(json.dumps(rec) + "\n")
    return {"ok": True, "id": rec["id"]}


def _read_votes() -> list:
    rows = []
    if os.path.exists(_SURVEY_FILE):
        for line in open(_SURVEY_FILE):
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except Exception:
                continue
    return rows


@app.get("/survey/responses")
def survey_responses():
    """Lightweight list (no specs) of every vote, newest first."""
    out = [_response_summary(r) for r in _read_votes()]
    out.reverse()
    return {"responses": out}


@app.get("/survey/response/{rid}")
def survey_response(rid: str):
    for r in _read_votes():
        if r.get("id") == rid:
            return r
    raise HTTPException(status_code=404, detail="response not found")


def _response_summary(r: dict) -> dict:
    """Lightweight per-vote row (no specs) for list views."""
    return {"id": r.get("id"), "session_id": r.get("session_id"), "participant": r.get("participant"),
            "category": r.get("category"), "trial_id": r.get("trial_id"),
            "request": r.get("request"), "vote": r.get("vote"), "ogen_side": r.get("ogen_side"),
            "ogen_preferred": (r.get("vote") == r.get("ogen_side")) if r.get("vote") != "tie" else None,
            "reason": r.get("reason"), "ts": r.get("ts")}


@app.get("/survey/sessions")
def survey_sessions():
    """One row per participant session (grouped by session_id), newest first.
    Each session is one person's full survey run; drill into /survey/session/{sid}."""
    by_sid: dict = {}
    for r in _read_votes():
        sid = r.get("session_id")
        if sid is None:
            continue
        s = by_sid.setdefault(sid, {"session_id": sid, "participant": r.get("participant"),
                                    "n": 0, "ogen": 0, "baseline": 0,
                                    "tie": 0, "first_ts": None, "last_ts": None})
        if not s.get("participant") and r.get("participant"):
            s["participant"] = r.get("participant")
        s["n"] += 1
        if r.get("vote") == "tie":
            s["tie"] += 1
        elif r.get("vote") == r.get("ogen_side"):
            s["ogen"] += 1
        else:
            s["baseline"] += 1
        ts = r.get("ts")
        if ts is not None:
            s["first_ts"] = ts if s["first_ts"] is None else min(s["first_ts"], ts)
            s["last_ts"] = ts if s["last_ts"] is None else max(s["last_ts"], ts)
    sessions = sorted(by_sid.values(), key=lambda s: s["last_ts"] or 0, reverse=True)
    return {"sessions": sessions}


@app.get("/survey/session/{sid}")
def survey_session(sid: str):
    """All responses for one participant session, in answered order (oldest first)."""
    rows = [_response_summary(r) for r in _read_votes() if r.get("session_id") == sid]
    if not rows:
        raise HTTPException(status_code=404, detail="session not found")
    rows.sort(key=lambda r: r["ts"] or 0)
    return {"session_id": sid, "responses": rows}


@app.get("/survey/results")
def survey_results():
    """Aggregate per category: ogen-preferred (vote == ogen_side), baseline, tie, N."""
    cats: dict = {}
    total = 0
    sessions: set = set()
    if os.path.exists(_SURVEY_FILE):
        for line in open(_SURVEY_FILE):
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            total += 1
            sessions.add(r.get("session_id"))
            d = cats.setdefault(r.get("category", "?"),
                                {"ogen": 0, "baseline": 0, "tie": 0, "n": 0})
            d["n"] += 1
            if r.get("vote") == "tie":
                d["tie"] += 1
            elif r.get("vote") == r.get("ogen_side"):
                d["ogen"] += 1
            else:
                d["baseline"] += 1
    return {"total": total, "sessions": len(sessions), "categories": cats}


def _chat_stream_event_generator(message: str, context: str, thread_id: str | None = None):
    """Shared SSE generator for chat streaming.

    Design goal:
    - Tool-calling only: UI JSON must come from the generate_ui tool.
    - LLM decides: If showing UI is helpful, call the tool.
    - A stable thread_id (from the client) keeps conversation memory across
      turns; a random fallback makes a one-off thread when none is supplied.
    """

    resolved_thread_id = thread_id or f"thread_{os.urandom(4).hex()}"

    async def event_generator():
        try:
            print(f"📩 Starting stream for message: {message} (Context: {context}, thread: {resolved_thread_id})")

            config = {"configurable": {"thread_id": resolved_thread_id}}
            emitted_text = ""

            user_content = message if context == "default" else f"{message} [context_mode: {context}]"
            inputs = {
                "messages": [
                    {
                        "role": "user",
                        "content": user_content,
                    }
                ]
            }

            async for event in agent.astream(
                cast(Any, inputs),
                config=cast(Any, config),
                stream_mode="updates",
            ):
                if not isinstance(event, dict):
                    continue

                for _node_name, node_output in event.items():
                    if not isinstance(node_output, dict):
                        continue

                    node_messages = node_output.get("messages", [])
                    for msg in node_messages:
                        msg_type = getattr(msg, "type", None) or (
                            msg.get("type") if isinstance(msg, dict) else None
                        )

                        # Text from AI messages
                        if msg_type == "ai" or (
                            isinstance(msg, dict) and msg.get("type") == "ai"
                        ):
                            content = getattr(msg, "content", None) or (
                                msg.get("content") if isinstance(msg, dict) else None
                            )
                            if not content or not isinstance(content, str):
                                continue

                            if content.startswith(emitted_text):
                                delta = content[len(emitted_text) :]
                            else:
                                delta = content

                            if delta:
                                emitted_text = content
                                yield ServerSentEvent(
                                    data=json.dumps(
                                        {
                                            "type": StreamEventType.TEXT.value,
                                            "content": delta,
                                        },
                                        ensure_ascii=False,
                                    )
                                )

                        # Tool results from ToolMessage
                        if msg_type == "tool" or (
                            isinstance(msg, dict) and msg.get("type") == "tool"
                        ):
                            msg_content = getattr(msg, "content", None) or (
                                msg.get("content") if isinstance(msg, dict) else None
                            )
                            if not msg_content:
                                continue

                            try:
                                tool_result = (
                                    json.loads(msg_content)
                                    if isinstance(msg_content, str)
                                    else msg_content
                                )
                            except Exception:
                                continue

                            if isinstance(tool_result, dict) and tool_result.get(
                                "success"
                            ):
                                surface = tool_result.get("surface")
                                if surface:
                                    # perform_action: route by the policy-decided surface.
                                    if surface == "direct_act":
                                        yield ServerSentEvent(
                                            data=json.dumps(
                                                {
                                                    "type": StreamEventType.ACTION.value,
                                                    "surface": surface,
                                                    "effect": tool_result.get("effect"),
                                                    "audit": tool_result.get("audit"),
                                                },
                                                ensure_ascii=False,
                                            )
                                        )
                                    elif surface in ("consent_ui", "data_ui") and tool_result.get("spec"):
                                        yield ServerSentEvent(
                                            data=json.dumps(
                                                {
                                                    "type": StreamEventType.UI.value,
                                                    "uiTree": tool_result.get("spec"),
                                                    "surface": surface,
                                                    "audit": tool_result.get("audit"),
                                                },
                                                ensure_ascii=False,
                                            )
                                        )
                                    # surface == "answer": the AI text reply already covers it.
                                else:
                                    # generate_ui: emit the produced UI tree.
                                    ui_tree = tool_result.get("ui_tree")
                                    if ui_tree:
                                        yield ServerSentEvent(
                                            data=json.dumps(
                                                {
                                                    "type": StreamEventType.UI.value,
                                                    "uiTree": ui_tree,
                                                },
                                                ensure_ascii=False,
                                            )
                                        )

            yield ServerSentEvent(
                data=json.dumps(
                    {"type": StreamEventType.DONE.value}, ensure_ascii=False
                )
            )

        except Exception as e:
            print(f"🔥 Stream Error: {str(e)}")
            import traceback

            traceback.print_exc()
            yield ServerSentEvent(
                data=json.dumps(
                    {"type": StreamEventType.ERROR.value, "error": str(e)},
                    ensure_ascii=False,
                )
            )

    return event_generator


# Browser EventSource requires GET (no request body).
@app.get("/chat/stream")
async def chat_stream(message: str, context: str = "default", thread_id: str | None = None):
    """
    Response with Server-Sent Events
    When the agent calls a tool, it sends a UI event, and the text response is sent as a text event.
    """
    event_generator = _chat_stream_event_generator(message, context, thread_id)
    return EventSourceResponse(event_generator())


@app.post("/chat/stream")
async def chat_stream_post(request: ChatRequest):
    event_generator = _chat_stream_event_generator(request.message, request.context, request.thread_id)
    return EventSourceResponse(event_generator())


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000)
