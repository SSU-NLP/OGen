"""Shared builder for the Zero-UI LangGraph agent.

Extracted from main.py so the eval harness (eval/routing_eval.py) constructs the EXACT
same agent the server uses — the measurement can't drift from the product.
"""
from pydantic import SecretStr
from langchain_openai import ChatOpenAI
from langchain.agents import create_agent

from ogen_stream.ui_generator import UIGenerationPipeline
from ogen_stream.tools import create_langchain_tool, create_action_tool

TOOL_CALLING_SYSTEM_PROMPT = (
    "You are a Zero-UI assistant. The best UI is often no UI. For each request choose the "
    "MINIMAL response surface by routing to a tool:\n"
    "(A) plain text — when text alone is sufficient.\n"
    "(B) perform_action — when the request maps to a known action (change theme, toggle "
    "notifications, delete account, show today's data). You only pick the best action_id; "
    "the POLICY decides whether to act directly, show a consent control, or show data. "
    "NEVER decide yourself whether consent or a UI is needed.\n"
    "(C) generate_ui — when the user asks to build/show a screen that is NOT a registered "
    "action.\n"
    "Prefer perform_action for action-like requests (e.g. '다크모드로 바꿔줘', '알림 켜줘', "
    "'계정 삭제', '오늘 데이터 보여줘'). Never invent component types not in the knowledge graph.\n"
    "After a tool runs, DO NOT describe the component tree, JSON, or internal structure. "
    "Reply only with a short, friendly note (one or two sentences) — "
    "e.g. confirm what you did, or how to use what is shown. Never paste JSON or code blocks.\n"
    "ALWAYS respond in English, regardless of the language the user writes in."
)


def build_assistant_llm(assist: dict) -> ChatOpenAI:
    """Construct the assistant ChatOpenAI from a loaded assistant config dict."""
    kwargs = dict(
        model=assist["model"],
        api_key=SecretStr(assist["api_key"]) if assist.get("api_key") else None,
        base_url=assist["base_url"],
        temperature=assist["temperature"],
    )
    if assist.get("extra_body"):
        # Forwarded into the chat-completions request (e.g. disable Qwen3 thinking).
        kwargs["extra_body"] = assist["extra_body"]
    return ChatOpenAI(**kwargs)


def build_zero_ui_agent(engine, llm, checkpointer=None):
    """Build the Zero-UI routing agent: generate_ui + perform_action tools + routing prompt.
    The same construction the server (/chat/stream) uses."""
    pipeline = UIGenerationPipeline(engine)
    tools = [create_langchain_tool(pipeline), create_action_tool(engine)]
    return create_agent(
        llm, tools, system_prompt=TOOL_CALLING_SYSTEM_PROMPT, checkpointer=checkpointer
    )
