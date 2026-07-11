"""
State type definitions (independent of LangGraph).
"""
from typing import TypedDict, Any


class GraphState(TypedDict, total=False):
    """
    Graph state structure (independent of LangGraph).
    Converted to a LangGraph state by the demo server.
    """
    messages: list  # message list (converted via add_messages in LangGraph)
    user_query: str
    requirement_analysis: dict[str, Any] | None
    anchor_uri: str | None
    ui_tree: dict[str, Any] | None
    error: str | None

