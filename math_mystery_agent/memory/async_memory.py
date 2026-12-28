"""Non-blocking, asynchronous background memory consolidation.

Expensive memory extraction, PII scrubbing (including optional Cloud DLP RPCs),
and persistence to ``VertexAiMemoryBankService`` or ``SqliteVectorMemoryService``
are scheduled via ``asyncio.create_task`` with bounded concurrency so the
player's interactive UI never waits on memory writes.
"""

from __future__ import annotations

import asyncio
import copy
import time
from collections.abc import Coroutine
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from google.adk.memory.base_memory_service import BaseMemoryService
from google.adk.memory.memory_entry import MemoryEntry
from google.adk.sessions.session import Session
from google.genai import types
from opentelemetry import trace

from math_mystery_agent.config import get_settings
from math_mystery_agent.memory.persistence import SqliteVectorMemoryService, get_memory_service
from math_mystery_agent.observability.logging_config import get_logger
from math_mystery_agent.observability.pii_redaction import PiiRedactor, get_pii_redactor
from math_mystery_agent.observability.tracing import get_tracer

logger = get_logger("memory.async_consolidator")


@dataclass(frozen=True)
class ConsolidationMetrics:
    """Snapshot of background memory consolidation counters."""

    scheduled: int
    completed: int
    failed: int
    in_flight: int


class AsyncMemoryConsolidator:
    """Schedules and tracks background ``asyncio`` memory-consolidation tasks."""

    def __init__(
        self,
        *,
        memory_service: BaseMemoryService | None = None,
        redactor: PiiRedactor | None = None,
        max_concurrency: int = 4,
    ) -> None:
        self._memory_service = memory_service
        self._redactor = redactor or get_pii_redactor()
        self._max_concurrency = max(1, max_concurrency)
        self._semaphore: asyncio.Semaphore | None = None
        self._semaphore_loop: asyncio.AbstractEventLoop | None = None
        self._pending_tasks: set[asyncio.Task[None]] = set()
        self._scheduled = 0
        self._completed = 0
        self._failed = 0

    def _get_service(self) -> BaseMemoryService:
        return self._memory_service or get_memory_service()

    def _get_semaphore(self) -> asyncio.Semaphore:
        loop = asyncio.get_running_loop()
        if self._semaphore is None or self._semaphore_loop is not loop:
            self._semaphore = asyncio.Semaphore(self._max_concurrency)
            self._semaphore_loop = loop
        return self._semaphore

    def _spawn(self, coro: Coroutine[Any, Any, None], *, name: str) -> asyncio.Task[None]:
        task = asyncio.create_task(coro, name=name)
        self._pending_tasks.add(task)
        self._scheduled += 1
        task.add_done_callback(self._pending_tasks.discard)
        return task

    def _scrub_session_snapshot(self, session: Session) -> Session:
        """Clone and PII-redact a session before passing it to any memory backend."""
        snapshot = copy.deepcopy(session)
        snapshot.state = self._redactor.redact_value(
            dict(snapshot.state or {}), use_cloud_dlp=False
        )
        for event in snapshot.events:
            if event.content and event.content.parts:
                for part in event.content.parts:
                    if part.text:
                        part.text = self._redactor.redact_text(
                            part.text,
                            use_cloud_dlp=True,
                        ).text
        return snapshot

    async def _run_session_consolidation(
        self,
        session_snapshot: Session,
        parent_span_context: trace.SpanContext | None,
    ) -> None:
        tracer = get_tracer()
        links = (
            [trace.Link(parent_span_context)]
            if parent_span_context is not None and parent_span_context.is_valid
            else []
        )
        started = time.perf_counter()
        async with self._get_semaphore():
            with tracer.start_as_current_span(
                "mystery.memory.consolidate_session",
                links=links,
            ) as span:
                span.set_attribute("mystery.session_id", session_snapshot.id)
                span.set_attribute("mystery.background", True)
                try:
                    scrubbed = await asyncio.to_thread(
                        self._scrub_session_snapshot,
                        session_snapshot,
                    )
                    await self._get_service().add_session_to_memory(scrubbed)
                    self._completed += 1
                    duration_ms = round((time.perf_counter() - started) * 1000, 2)
                    span.set_attribute("mystery.status", "success")
                    logger.info(
                        "async_memory_consolidated",
                        session_id=session_snapshot.id,
                        duration_ms=duration_ms,
                        event_count=len(scrubbed.events),
                    )
                except Exception as exc:
                    self._failed += 1
                    duration_ms = round((time.perf_counter() - started) * 1000, 2)
                    span.set_status(trace.StatusCode.ERROR, type(exc).__name__)
                    logger.warning(
                        "async_memory_consolidation_failed",
                        session_id=session_snapshot.id,
                        duration_ms=duration_ms,
                        error_type=type(exc).__name__,
                        error_message=str(exc),
                    )

    async def _run_note_consolidation(
        self,
        *,
        app_name: str,
        user_id: str,
        text: str,
        metadata: dict[str, Any],
        parent_span_context: trace.SpanContext | None,
    ) -> None:
        tracer = get_tracer()
        links = (
            [trace.Link(parent_span_context)]
            if parent_span_context is not None and parent_span_context.is_valid
            else []
        )
        started = time.perf_counter()
        async with self._get_semaphore():
            with tracer.start_as_current_span(
                "mystery.memory.consolidate_note",
                links=links,
            ) as span:
                span.set_attribute("mystery.background", True)
                try:
                    redaction = await asyncio.to_thread(
                        self._redactor.redact_text,
                        text,
                        use_cloud_dlp=True,
                    )
                    service = self._get_service()
                    if isinstance(service, SqliteVectorMemoryService):
                        await service.store_note(
                            app_name=app_name,
                            user_id=user_id,
                            text=redaction.text,
                            metadata=metadata,
                        )
                    else:
                        entry = MemoryEntry(
                            author="memory_consolidator",
                            content=types.Content(
                                role="model",
                                parts=[types.Part.from_text(text=redaction.text)],
                            ),
                            custom_metadata=metadata,
                        )
                        await service.add_memory(
                            app_name=app_name,
                            user_id=user_id,
                            memories=[entry],
                        )
                    self._completed += 1
                    span.set_attribute("mystery.pii_redacted", redaction.redacted)
                    logger.info(
                        "async_memory_note_saved",
                        app_name=app_name,
                        pii_redacted=redaction.redacted,
                        duration_ms=round((time.perf_counter() - started) * 1000, 2),
                    )
                except Exception as exc:
                    self._failed += 1
                    span.set_status(trace.StatusCode.ERROR, type(exc).__name__)
                    logger.warning(
                        "async_memory_note_failed",
                        app_name=app_name,
                        error_type=type(exc).__name__,
                        error_message=str(exc),
                    )

    def schedule_session_consolidation(self, session: Session) -> asyncio.Task[None] | None:
        """Fire-and-forget consolidation of a session without blocking the caller."""
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            logger.debug("async_memory_skipped_no_loop", session_id=session.id)
            return None

        # Snapshot synchronously to avoid mutating-while-iterating races on the live session.
        snapshot = Session(
            id=session.id,
            app_name=session.app_name,
            user_id=session.user_id,
            state=dict(session.state or {}),
            events=list(session.events[-6:]),
            last_update_time=session.last_update_time,
        )
        parent_ctx = trace.get_current_span().get_span_context()
        return self._spawn(
            self._run_session_consolidation(snapshot, parent_ctx),
            name=f"consolidate-session-{session.id}",
        )

    def schedule_note(
        self,
        *,
        app_name: str,
        user_id: str,
        text: str,
        metadata: dict[str, Any] | None = None,
    ) -> asyncio.Task[None] | None:
        """Schedule a background, PII-scrubbed learner memory note write."""
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            logger.debug("async_memory_note_skipped_no_loop", app_name=app_name)
            return None

        parent_ctx = trace.get_current_span().get_span_context()
        return self._spawn(
            self._run_note_consolidation(
                app_name=app_name,
                user_id=user_id,
                text=text,
                metadata=dict(metadata or {}),
                parent_span_context=parent_ctx,
            ),
            name=f"consolidate-note-{user_id}",
        )

    async def drain(self, *, timeout: float = 5.0) -> None:
        """Wait for all in-flight background memory tasks to finish (for shutdown/tests)."""
        if not self._pending_tasks:
            return
        pending = list(self._pending_tasks)
        _, still_pending = await asyncio.wait(pending, timeout=timeout)
        for task in still_pending:
            task.cancel()
        if still_pending:
            await asyncio.gather(*still_pending, return_exceptions=True)

    def metrics(self) -> ConsolidationMetrics:
        """Return current background task counters."""
        return ConsolidationMetrics(
            scheduled=self._scheduled,
            completed=self._completed,
            failed=self._failed,
            in_flight=len(self._pending_tasks),
        )


@lru_cache(maxsize=1)
def get_memory_consolidator() -> AsyncMemoryConsolidator:
    """Return the cached ``AsyncMemoryConsolidator`` singleton."""
    cfg = get_settings()
    return AsyncMemoryConsolidator(max_concurrency=cfg.async_memory_max_concurrency)


def reset_memory_consolidator_cache() -> None:
    """Clear the cached consolidator singleton (primarily for tests)."""
    get_memory_consolidator.cache_clear()
