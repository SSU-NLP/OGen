"""
Event stream type definitions and processing helpers.
"""
from typing import TypedDict, Literal, AsyncIterator
from enum import Enum
import json


class StreamEventType(str, Enum):
    """Stream event type."""
    TEXT = "text"
    UI = "ui"
    ACTION = "action"   # Zero-UI: the agent performed an action directly (no UI surface)
    ERROR = "error"
    DONE = "done"


class StreamEvent(TypedDict, total=False):
    """Stream event structure."""
    type: StreamEventType
    content: str | None
    uiTree: dict | None
    # Zero-UI surface routing: the symbolic policy decision behind this frame.
    surface: str | None        # "direct_act" | "consent_ui" | "data_ui" | "answer"
    effect: dict | None        # direct_act: {key, value, label} the client applies
    audit: list | None         # [{action, surface, reason, ...}] — why this surface
    error: str | None


def format_sse_event(event: StreamEvent) -> str:
    """
    Convert a stream event to SSE format.

    Args:
        event: StreamEvent dict

    Returns:
        str: SSE-formatted string ("data: {...}\n\n")
    """
    # Convert Enum to string
    event_dict = {
        "type": event["type"].value if isinstance(event["type"], StreamEventType) else event["type"],
        "content": event.get("content"),
        "uiTree": event.get("uiTree"),
        "surface": event.get("surface"),
        "effect": event.get("effect"),
        "audit": event.get("audit"),
        "error": event.get("error")
    }
    # Drop None values
    event_dict = {k: v for k, v in event_dict.items() if v is not None}
    data = json.dumps(event_dict, ensure_ascii=False)
    return f"data: {data}\n\n"


def parse_sse_data(data: str) -> StreamEvent | None:
    """
    Parse SSE data into a StreamEvent.

    Args:
        data: string in SSE "data: {...}" format

    Returns:
        StreamEvent | None: parsed event, or None
    """
    try:
        if data.startswith("data: "):
            json_str = data[6:]  # strip "data: "
            event_dict = json.loads(json_str)
            return StreamEvent(**event_dict)
    except (json.JSONDecodeError, KeyError, TypeError) as e:
        print(f"Failed to parse SSE data: {e}")
        return None
    return None

