"""Assistant (agent) model config — separate from the on-device engine/fill model.

The LangGraph agent that routes NL -> tool calls (Zero-UI surface decisions + generate_ui)
needs a capable **tool-calling** model; small on-device models emit tool calls unreliably.
The engine's UI *fill* can stay small/on-device. This loads the assistant model config in
priority order:

  1. env vars  ASSISTANT_MODEL / ASSISTANT_BASE_URL / ASSISTANT_API_KEY / ASSISTANT_TEMPERATURE
  2. apps/server/assistant.config.json   (api_key may be "env:VAR" so secrets stay out of the file)
  3. fallback to the engine's OPENAI_API_KEY / OPENAI_BASE_URL / OGEN_MODEL (single-model dev default)

Intended for an OpenRouter (or OpenAI-compatible) proxy: set base_url to the proxy's /v1 and
model to e.g. "openai/gpt-4o-mini" or "anthropic/claude-3.5-sonnet".
"""
from __future__ import annotations

import json
import os
from pathlib import Path

_CONFIG_PATH = Path(__file__).with_name("assistant.config.json")


def _resolve_secret(val: str | None) -> str | None:
    """Allow api_key to reference an env var: "env:NAME" or "${NAME}". Else literal."""
    if not val:
        return None
    val = val.strip()
    if val.startswith("env:"):
        return os.getenv(val[4:].strip())
    if val.startswith("${") and val.endswith("}"):
        return os.getenv(val[2:-1].strip())
    return val


def load_assistant_config() -> dict:
    """Return {model, base_url, api_key, temperature, source} for the assistant agent."""
    file_cfg: dict = {}
    if _CONFIG_PATH.exists():
        try:
            file_cfg = json.loads(_CONFIG_PATH.read_text() or "{}") or {}
        except Exception as e:  # malformed file must not crash startup
            print(f"⚠️ Failed to read {_CONFIG_PATH.name}: {e}")

    # engine defaults (single-model fallback so nothing breaks without a config)
    eng_key = os.getenv("OPENAI_API_KEY")
    eng_base = os.getenv("OPENAI_BASE_URL")
    eng_model = os.getenv("OGEN_MODEL")

    model = os.getenv("ASSISTANT_MODEL") or file_cfg.get("model") or eng_model or "gpt-4o-mini"
    base_url = os.getenv("ASSISTANT_BASE_URL") or file_cfg.get("base_url") or eng_base
    api_key = (
        os.getenv("ASSISTANT_API_KEY")
        or _resolve_secret(file_cfg.get("api_key"))
        or eng_key
    )

    temperature = file_cfg.get("temperature", 0)
    if os.getenv("ASSISTANT_TEMPERATURE") is not None:
        try:
            temperature = float(os.environ["ASSISTANT_TEMPERATURE"])
        except ValueError:
            pass

    # Pass-through request body extras (e.g. vLLM chat_template_kwargs to disable Qwen3
    # thinking, which otherwise burns the token budget before emitting a tool call).
    extra_body = file_cfg.get("extra_body") or None

    if os.getenv("ASSISTANT_MODEL") or os.getenv("ASSISTANT_BASE_URL"):
        source = "env"
    elif file_cfg.get("model") or file_cfg.get("base_url"):
        source = _CONFIG_PATH.name
    else:
        source = "engine-fallback (OPENAI_*/OGEN_MODEL)"

    return {
        "model": model,
        "base_url": base_url,
        "api_key": api_key,
        "temperature": temperature,
        "extra_body": extra_body,
        "source": source,
    }
