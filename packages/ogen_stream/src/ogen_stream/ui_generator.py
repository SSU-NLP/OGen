"""
UI generation process abstraction.
"""

from typing import AsyncIterator
from .engine import OgenEngine
from .stream import StreamEvent, StreamEventType


class UIGenerationPipeline:
    """
    Manages the full UI generation pipeline.
    Each stage can be run independently and encapsulates its own result.
    """

    def __init__(self, engine: OgenEngine):
        """
        Args:
            engine: OgenEngine instance
        """
        self.engine = engine

    def analyze_requirement(self, user_query: str) -> dict:
        """
        Requirement analysis stage.

        Args:
            user_query: user request string

        Returns:
            dict: requirement analysis result
        """
        return self.engine.analyze_requirement(user_query)

    def find_anchor(
        self, user_query: str, requirement_analysis: dict | None = None
    ) -> str | None:
        """
        Anchor node selection stage.

        Args:
            user_query: user request string
            requirement_analysis: requirement analysis result (optional)

        Returns:
            str | None: anchor node URI, or None
        """
        return self.engine.find_anchor_node_with_llm(user_query, requirement_analysis)

    def get_context(
        self,
        anchor_uri: str,
        user_query: str = "",
        requirement_analysis: dict | None = None,
    ) -> list:
        """
        Graph context retrieval stage.

        Args:
            anchor_uri: anchor node URI

        Returns:
            list: list of child component info
        """
        return self.engine.get_subgraph_context(
            anchor_uri,
            user_query=user_query,
            requirement_analysis=requirement_analysis,
        )

    def generate_with_context(
        self,
        user_query: str,
        requirement_analysis: dict,
        anchor_name: str,
        context: list,
        context_mode: str = "default",
    ) -> dict:
        """
        UI generation using the retrieved context.

        Args:
            user_query: user request string
            requirement_analysis: requirement analysis result
            anchor_name: anchor node name
            context: graph context (child component info)
            context_mode: context mode (default, low-vision, etc.)

        Returns:
            dict: UI generation result
        """
        return self.engine._generate_ui_with_context(
            user_query, requirement_analysis, anchor_name, context, context_mode
        )



    async def generate_ui_stream(
        self, user_query: str, context_mode: str = "default"
    ) -> AsyncIterator[StreamEvent]:
        """
        Stream the UI generation process.

        Args:
            user_query: user request string
            context_mode: context mode

        Yields:
            StreamEvent: per-stage events
        """
        # Step 1: Analyze requirement
        yield StreamEvent(
            type=StreamEventType.TEXT, content="Analyzing request..."
        )
        requirement_analysis = self.analyze_requirement(user_query)

        # Step 2: Find anchor
        yield StreamEvent(
            type=StreamEventType.TEXT, content="Searching for matching component..."
        )
        anchor_uri = self.find_anchor(user_query, requirement_analysis)

        if not anchor_uri:
            yield StreamEvent(
                type=StreamEventType.ERROR,
                error="No valid anchor node was found in the knowledge graph.",
            )
            return

        # Step 3: Retrieve Graph Context
        yield StreamEvent(
            type=StreamEventType.TEXT,
            content=f"Retrieving component info for {anchor_uri}...",
        )
        context = self.get_context(
            anchor_uri,
            user_query=user_query,
            requirement_analysis=requirement_analysis,
        )

        if not context:
            yield StreamEvent(
                type=StreamEventType.ERROR,
                error="No usable subgraph context was retrieved from the knowledge graph.",
            )
            return

        # Step 4: Generate UI
        yield StreamEvent(
            type=StreamEventType.TEXT, content="Generating UI..."
        )
        result = self.generate_with_context(
            user_query, requirement_analysis, anchor_uri, context, context_mode
        )

        if result.get("error"):
            yield StreamEvent(
                type=StreamEventType.ERROR,
                error=result["error"],
            )
            return

        yield StreamEvent(type=StreamEventType.UI, uiTree=result.get("generated_spec"))
        yield StreamEvent(type=StreamEventType.DONE)


# Standalone functions (optional use)
def analyze_user_requirement(engine: OgenEngine, user_query: str) -> dict:
    """
    Requirement analysis function.

    Args:
        engine: OgenEngine instance
        user_query: user request string

    Returns:
        dict: requirement analysis result
    """
    return engine.analyze_requirement(user_query)


def find_ui_anchor(
    engine: OgenEngine, user_query: str, requirement_analysis: dict | None = None
) -> str | None:
    """
    Anchor node selection function.

    Args:
        engine: OgenEngine instance
        user_query: user request string
        requirement_analysis: requirement analysis result (optional)

    Returns:
        str | None: anchor node URI, or None
    """
    return engine.find_anchor_node_with_llm(user_query, requirement_analysis)


def generate_ui_spec(
    engine: OgenEngine,
    user_query: str,
    requirement_analysis: dict | None = None,
    anchor_uri: str | None = None,
    context_mode: str = "default",
) -> dict:
    """
    UI spec generation function (runs the whole process at once).

    Args:
        engine: OgenEngine instance
        user_query: user request string
        requirement_analysis: requirement analysis result (optional, auto-analyzed if omitted)
        anchor_uri: anchor node URI (optional, auto-selected if omitted)
        context_mode: context mode

    Returns:
        dict: UI generation result
    """
    pipeline = UIGenerationPipeline(engine)

    # Analyze requirement if not provided
    if requirement_analysis is None:
        requirement_analysis = pipeline.analyze_requirement(user_query)

    # Find anchor URI if not provided
    if anchor_uri is None:
        anchor_uri = pipeline.find_anchor(user_query, requirement_analysis)

    if not anchor_uri:
        return {
            "error": "No valid anchor node was found in the knowledge graph.",
            "reason": "Closed-world synthesis requires a registry-backed KG anchor.",
            "requirement_analysis": requirement_analysis,
        }

    context = pipeline.get_context(
        anchor_uri,
        user_query=user_query,
        requirement_analysis=requirement_analysis,
    )

    return pipeline.generate_with_context(
        user_query, requirement_analysis, anchor_uri, context, context_mode
    )
