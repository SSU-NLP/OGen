"""
UI generation functions (independent of Langchain Tool)
Wrapped as a Langchain Tool for use in the demo server
"""

from typing import Optional
import json
from pydantic import BaseModel, Field
from .ui_generator import UIGenerationPipeline


class GenerateUIToolInput(BaseModel):
    """Input schema for UI generation function"""

    user_query: str = Field(description="User's UI generation request")
    context_mode: str = Field(
        default="default", description="Context mode (default, low-vision, etc.)"
    )


def generate_ui(
    pipeline: UIGenerationPipeline, user_query: str, context_mode: str = "default"
) -> dict:
    """
    UI generation function - wrapped as a Langchain Tool for use

    Args:
        pipeline: UIGenerationPipeline instance
        user_query: User's UI generation request
        context_mode: Context mode

    Returns:
        dict: UI generation result
    """
    try:
        # Use the same closed-world synthesis pipeline as the experiments
        # (multi-seed retrieval -> deterministic composition plan -> constrained
        # fill -> validate/repair -> Fallback coercion). The older anchor +
        # agentic-pruning path is kept on UIGenerationPipeline for reference but
        # is no longer the demo path, so the demo matches the evaluated system.
        result = pipeline.engine.reason(user_query, context_mode=context_mode)

        spec = result.get("generated_spec")
        req = result.get("requirement_analysis")

        # A produced spec is always in-catalog (Fallback-coerced if needed), so it
        # renders even when degraded. Only treat a truly empty result as failure.
        if not spec:
            return {
                "success": False,
                "error": result.get("error", "No UI could be synthesized."),
                "reason": result.get("reason"),
                "ui_tree": None,
                "requirement_analysis": req,
            }

        return {
            "success": True,
            "ui_tree": spec,
            "source_anchor": result.get("source_anchor"),
            "requirement_analysis": req,
            "validated": result.get("validated"),
            "degraded": result.get("degraded"),
            "fallback_count": result.get("fallback_count"),
            "validation_attempts": result.get("validation_attempts"),
        }
    except Exception as e:
        return {"success": False, "error": str(e), "ui_tree": None}


# Langchain Tool wrapper (optional, used in demo server)
def create_langchain_tool(pipeline: UIGenerationPipeline):
    """
    Create a Langchain Tool (optional dependency)
    Wraps with langchain_core.tools.BaseTool for use in the demo server

    Args:
        pipeline: UIGenerationPipeline instance

    Returns:
        BaseTool: Langchain Tool instance (when langchain_core is installed)

    """
    try:
        from langchain_core.tools import BaseTool
        from langchain_core.tools.base import ArgsSchema

        class GenerateUITool(BaseTool):
            """UI generation tool - called when the Agent needs it"""

            name: str = "generate_ui"
            description: str = """
            Generate an enterprise UI JSON specification using ONLY the company's registered components
            from the knowledge graph.

            Call this tool when:
            - The user asks to create/build/show a screen or UI (forms, pages, cards, flows)
            - The user asks "how to do X" and showing the UI would help them understand or act
            - The user intent can be expressed as UI using existing components

            Do NOT call this tool when:
            - A plain text answer is sufficient and no UI would help

            Rules:
            - Never invent component types that do not exist in the knowledge graph.
            - If you cannot map the request to existing components, ask a clarifying question instead.
            - Use `context_mode` from the conversation if provided.

            Examples:
            - "로그인 폼 만들어줘"
            - "검색 바를 추가해줘"
            - "로그인 어떻게 해?" (UI helps, so call the tool)
            """
            args_schema: ArgsSchema | None = GenerateUIToolInput
            _pipeline: UIGenerationPipeline

            def __init__(self, pipeline: UIGenerationPipeline, **kwargs):
                super().__init__(**kwargs)
                self._pipeline = pipeline

            def _run(self, user_query: str, context_mode: str = "default") -> str:
                # ToolMessage content should be JSON for reliable parsing in SSE.
                return json.dumps(
                    generate_ui(self._pipeline, user_query, context_mode),
                    ensure_ascii=False,
                )

            async def _arun(
                self, user_query: str, context_mode: str = "default"
            ) -> str:
                return self._run(user_query, context_mode)

        return GenerateUITool(pipeline=pipeline)
    except ImportError:
        raise ImportError(
            "langchain_core is required to create Langchain Tool. "
            "Install it with: pip install langchain-core"
        )


# --- Zero-UI: action-performing tool (surface decided by policy, not the model) ---
class PerformActionToolInput(BaseModel):
    """Input schema for the action tool."""

    action_id: str = Field(
        description="Which registered action best matches the request. One of: "
        "set_theme, toggle_notifications, delete_account, show_today_data."
    )
    params: dict = Field(
        default_factory=dict,
        description='Optional params, e.g. {"value": "dark"} for set_theme.',
    )


def perform_action(engine, action_id: str, params: Optional[dict] = None) -> dict:
    """Run the symbolic surface router for one action. The POLICY (engine.derive_surface_plan)
    decides whether to act directly, show a consent control, show data, or answer — the model
    only chose the action_id."""
    try:
        plan = engine.derive_surface_plan(action_id, params or {})
        return {"success": True, **plan}
    except Exception as e:
        return {"success": False, "error": str(e), "surface": "answer"}


def create_action_tool(engine):
    """Langchain tool that maps a chosen action_id to a policy-decided response surface."""
    try:
        from langchain_core.tools import BaseTool
        from langchain_core.tools.base import ArgsSchema

        class PerformActionTool(BaseTool):
            name: str = "perform_action"
            description: str = """
            Perform a user-requested action. The POLICY decides the response surface
            (act directly with no UI / show a minimal consent control / show data) — you only
            choose which action_id best matches the request. NEVER decide yourself whether
            consent is needed or whether to show a UI; that is governed by policy.

            Available action_id:
            - set_theme: change light/dark theme. params {"value": "dark"|"light"}.
            - toggle_notifications: enable/disable notifications.
            - delete_account: delete the user's account.
            - show_today_data: show today's data.

            Call this (not a text answer) for requests like "다크모드로 바꿔줘", "알림 켜줘",
            "계정 삭제", "오늘 데이터 보여줘".
            """
            args_schema: ArgsSchema | None = PerformActionToolInput
            _engine: object

            def __init__(self, engine, **kwargs):
                super().__init__(**kwargs)
                self._engine = engine

            def _run(self, action_id: str, params: Optional[dict] = None) -> str:
                return json.dumps(
                    perform_action(self._engine, action_id, params),
                    ensure_ascii=False,
                )

            async def _arun(self, action_id: str, params: Optional[dict] = None) -> str:
                return self._run(action_id, params)

        return PerformActionTool(engine=engine)
    except ImportError:
        raise ImportError(
            "langchain_core is required to create Langchain Tool. "
            "Install it with: pip install langchain-core"
        )
