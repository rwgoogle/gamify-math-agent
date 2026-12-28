"""ADK plugin triggering non-blocking background memory consolidation after each run."""

from __future__ import annotations

from google.adk.agents.invocation_context import InvocationContext
from google.adk.plugins.base_plugin import BasePlugin

from math_mystery_agent.memory.async_memory import (
    AsyncMemoryConsolidator,
    get_memory_consolidator,
)
from math_mystery_agent.observability.logging_config import get_logger

logger = get_logger("plugins.memory")


class AsyncMemoryPlugin(BasePlugin):
    """Schedules asynchronous, PII-scrubbed session memory consolidation post-turn."""

    def __init__(self, *, consolidator: AsyncMemoryConsolidator | None = None) -> None:
        super().__init__(name="starlight_async_memory_plugin")
        self._consolidator = consolidator

    def _get_consolidator(self) -> AsyncMemoryConsolidator:
        return self._consolidator or get_memory_consolidator()

    async def after_run_callback(
        self,
        *,
        invocation_context: InvocationContext,
    ) -> None:
        """Enqueue background memory consolidation without awaiting completion."""
        task = self._get_consolidator().schedule_session_consolidation(invocation_context.session)
        if task is not None:
            logger.debug(
                "async_memory_scheduled",
                session_id=invocation_context.session.id,
                task_name=task.get_name(),
            )

    async def close(self) -> None:
        """Gracefully drain pending background memory tasks on runner shutdown."""
        await self._get_consolidator().drain(timeout=4.0)
