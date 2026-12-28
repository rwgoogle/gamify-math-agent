"""Persistent ADK session and memory services (SQLite/PostgreSQL & Vertex AI).

Provides:
- ``create_session_service``: selects ADK's ``DatabaseSessionService`` (SQLite
  via ``aiosqlite`` locally, Cloud SQL PostgreSQL via ``asyncpg`` in production)
  or ``VertexAiSessionService`` on Vertex AI Agent Engine.
- ``SqliteVectorMemoryService``: persistent ``BaseMemoryService`` implementation
  backed by SQLite with L2-normalized embedding vectors, cosine-similarity
  retrieval, and mandatory PII redaction *before* any memory row is written.
- ``create_memory_service``: selects ``VertexAiMemoryBankService`` (when
  ``MEMORY_BACKEND=vertex_ai``) or ``SqliteVectorMemoryService``.
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
import threading
import uuid
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from google.adk.events.event import Event
from google.adk.memory.base_memory_service import BaseMemoryService, SearchMemoryResponse
from google.adk.memory.memory_entry import MemoryEntry
from google.adk.memory.vertex_ai_memory_bank_service import VertexAiMemoryBankService
from google.adk.sessions.base_session_service import BaseSessionService
from google.adk.sessions.database_session_service import DatabaseSessionService
from google.adk.sessions.session import Session
from google.adk.sessions.vertex_ai_session_service import VertexAiSessionService
from google.genai import types

from math_mystery_agent.config import AgentSettings, get_settings
from math_mystery_agent.memory.vector_math import cosine_similarity, embed_text
from math_mystery_agent.observability.logging_config import get_logger
from math_mystery_agent.observability.pii_redaction import PiiRedactor, get_pii_redactor
from math_mystery_agent.observability.tracing import get_tracer

logger = get_logger("memory.persistence")


def _extract_content_text(content: types.Content | None) -> str:
    if content is None or not content.parts:
        return ""
    chunks = [part.text.strip() for part in content.parts if part.text]
    return " ".join(c for c in chunks if c)


class SqliteVectorMemoryService(BaseMemoryService):
    """Persistent, PII-scrubbed SQLite vector-similarity ``BaseMemoryService``.

    All blocking SQLite writes and vector scans are dispatched through
    ``asyncio.to_thread`` so the event loop and UI remain responsive.
    """

    def __init__(
        self,
        db_path: str,
        *,
        redactor: PiiRedactor | None = None,
        max_results: int = 8,
    ) -> None:
        self._db_path = db_path
        self._redactor = redactor or get_pii_redactor()
        self._max_results = max(1, max_results)
        self._lock = threading.Lock()
        if db_path != ":memory:":
            Path(db_path).expanduser().parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock, self._conn:
            if self._db_path != ":memory:":
                self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS learner_memories (
                    memory_id TEXT PRIMARY KEY,
                    app_name TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    session_id TEXT,
                    author TEXT NOT NULL,
                    content_text TEXT NOT NULL,
                    metadata_json TEXT NOT NULL,
                    embedding_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )
            self._conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_learner_memories_owner
                ON learner_memories (app_name, user_id, created_at DESC);
                """
            )

    def _insert_text_sync(
        self,
        *,
        app_name: str,
        user_id: str,
        text: str,
        author: str,
        session_id: str | None = None,
        metadata: Mapping[str, object] | None = None,
        memory_id: str | None = None,
    ) -> tuple[str, bool]:
        # Mandatory PII scrubbing before any text or metadata touches disk.
        redaction = self._redactor.redact_text(text, use_cloud_dlp=True)
        clean_text = redaction.text.strip()
        if not clean_text:
            return "", redaction.redacted

        clean_meta = self._redactor.redact_value(dict(metadata or {}), use_cloud_dlp=False)
        if redaction.redacted:
            clean_meta["pii_redacted_types"] = list(redaction.findings)

        resolved_id = memory_id or f"mem-{uuid.uuid4().hex[:12]}"
        vec_json = json.dumps(embed_text(clean_text))
        now = datetime.now(UTC).isoformat()

        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO learner_memories (
                    memory_id, app_name, user_id, session_id, author,
                    content_text, metadata_json, embedding_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    resolved_id,
                    app_name,
                    user_id,
                    session_id,
                    author,
                    clean_text,
                    json.dumps(clean_meta, default=str),
                    vec_json,
                    now,
                ),
            )
        return resolved_id, redaction.redacted

    async def store_note(
        self,
        *,
        app_name: str,
        user_id: str,
        text: str,
        author: str = "memory_consolidator",
        session_id: str | None = None,
        metadata: Mapping[str, object] | None = None,
        memory_id: str | None = None,
    ) -> tuple[str, bool]:
        """Persist a single PII-redacted memory note asynchronously."""
        tracer = get_tracer()
        with tracer.start_as_current_span("mystery.memory.store_note") as span:
            span.set_attribute("mystery.app_name", app_name)
            mem_id, was_redacted = await asyncio.to_thread(
                self._insert_text_sync,
                app_name=app_name,
                user_id=user_id,
                text=text,
                author=author,
                session_id=session_id,
                metadata=metadata,
                memory_id=memory_id,
            )
            span.set_attribute("mystery.pii_redacted", was_redacted)
            return mem_id, was_redacted

    async def add_session_to_memory(self, session: Session) -> None:
        """Persist a PII-scrubbed digest of a session's events and learner state."""
        state = dict(session.state or {})
        summary_bits: list[str] = []
        if "user:favorite_theme" in state:
            summary_bits.append(f"Preferred analogy theme: {state['user:favorite_theme']}.")
        if "grade_level" in state:
            summary_bits.append(f"Active difficulty: Grade {state['grade_level']}.")
        if "solved_chapters" in state and state["solved_chapters"]:
            summary_bits.append(f"Solved chapters: {state['solved_chapters']}.")
        if "last_misconception" in state and state["last_misconception"]:
            summary_bits.append(f"Recent practice focus: {state['last_misconception']}.")
        if "total_score" in state:
            summary_bits.append(f"Score snapshot: {state['total_score']} points.")

        if summary_bits:
            await self.store_note(
                app_name=session.app_name,
                user_id=session.user_id,
                session_id=session.id,
                author="memory_consolidator",
                text=" ".join(summary_bits),
                metadata={"kind": "session_mastery_summary", "session_id": session.id},
                memory_id=f"summary-{session.id}",
            )

        if session.events:
            await self.add_events_to_memory(
                app_name=session.app_name,
                user_id=session.user_id,
                events=session.events[-4:],
                session_id=session.id,
                custom_metadata={"kind": "session_event"},
            )

    async def add_events_to_memory(
        self,
        *,
        app_name: str,
        user_id: str,
        events: Sequence[Event],
        session_id: str | None = None,
        custom_metadata: Mapping[str, object] | None = None,
    ) -> None:
        """Persist textual ADK events after scrubbing PII."""
        for event in events:
            text = _extract_content_text(event.content)
            if not text or len(text) < 4:
                continue
            event_id = getattr(event, "id", None) or uuid.uuid4().hex[:10]
            await self.store_note(
                app_name=app_name,
                user_id=user_id,
                session_id=session_id,
                author=event.author or "unknown",
                text=text[:600],
                metadata=custom_metadata,
                memory_id=f"evt-{event_id}",
            )

    async def add_memory(
        self,
        *,
        app_name: str,
        user_id: str,
        memories: Sequence[MemoryEntry],
        custom_metadata: Mapping[str, object] | None = None,
    ) -> None:
        """Persist explicit ``MemoryEntry`` records after scrubbing PII."""
        for entry in memories:
            text = _extract_content_text(entry.content)
            if not text:
                continue
            merged_meta: dict[str, Any] = dict(custom_metadata or {})
            if entry.custom_metadata:
                merged_meta.update(entry.custom_metadata)
            await self.store_note(
                app_name=app_name,
                user_id=user_id,
                author=entry.author or "agent",
                text=text,
                metadata=merged_meta,
                memory_id=entry.id,
            )

    def _search_sync(
        self,
        *,
        app_name: str,
        user_id: str,
        query: str,
        limit: int,
    ) -> list[MemoryEntry]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT memory_id, author, content_text, metadata_json, embedding_json, created_at
                FROM learner_memories
                WHERE app_name = ? AND user_id = ?
                ORDER BY created_at DESC
                LIMIT 200;
                """,
                (app_name, user_id),
            ).fetchall()

        query_vec = embed_text(query)
        ranked: list[tuple[float, sqlite3.Row]] = []
        for row in rows:
            vec: list[float] = json.loads(row["embedding_json"])
            score = cosine_similarity(query_vec, vec)
            ranked.append((score, row))
        ranked.sort(key=lambda item: (item[0], str(item[1]["created_at"])), reverse=True)

        entries: list[MemoryEntry] = []
        for score, row in ranked[:limit]:
            meta = json.loads(row["metadata_json"])
            meta["similarity_score"] = score
            entries.append(
                MemoryEntry(
                    id=str(row["memory_id"]),
                    author=str(row["author"]),
                    timestamp=str(row["created_at"]),
                    content=types.Content(
                        role="user" if row["author"] == "user" else "model",
                        parts=[types.Part.from_text(text=str(row["content_text"]))],
                    ),
                    custom_metadata=meta,
                )
            )
        return entries

    async def search_memory(
        self,
        *,
        app_name: str,
        user_id: str,
        query: str,
    ) -> SearchMemoryResponse:
        """Retrieve top-matching persisted memories via cosine similarity."""
        tracer = get_tracer()
        with tracer.start_as_current_span("mystery.memory.search") as span:
            span.set_attribute("mystery.app_name", app_name)
            entries = await asyncio.to_thread(
                self._search_sync,
                app_name=app_name,
                user_id=user_id,
                query=query,
                limit=self._max_results,
            )
            span.set_attribute("mystery.results_count", len(entries))
            return SearchMemoryResponse(memories=entries)

    def _delete_sync(
        self,
        *,
        app_name: str,
        user_id: str,
        memory_id: str | None = None,
    ) -> int:
        with self._lock, self._conn:
            if memory_id:
                cursor = self._conn.execute(
                    """
                    DELETE FROM learner_memories
                    WHERE app_name = ? AND user_id = ? AND memory_id = ?;
                    """,
                    (app_name, user_id, memory_id),
                )
            else:
                cursor = self._conn.execute(
                    "DELETE FROM learner_memories WHERE app_name = ? AND user_id = ?;",
                    (app_name, user_id),
                )
            return cursor.rowcount

    async def delete_memory(
        self,
        *,
        app_name: str,
        user_id: str,
        memory_id: str | None = None,
    ) -> None:
        """Delete one or all persisted memories for a user."""
        await asyncio.to_thread(
            self._delete_sync,
            app_name=app_name,
            user_id=user_id,
            memory_id=memory_id,
        )

    async def clear_user_memories(self, *, app_name: str, user_id: str) -> int:
        """Delete all memories for a user and return the number of removed rows."""
        return await asyncio.to_thread(
            self._delete_sync,
            app_name=app_name,
            user_id=user_id,
            memory_id=None,
        )

    def close(self) -> None:
        """Close the underlying SQLite connection."""
        with self._lock:
            self._conn.close()


def create_session_service(settings: AgentSettings | None = None) -> BaseSessionService:
    """Instantiate the configured persistent ADK session service."""
    cfg = settings or get_settings()
    if cfg.session_backend == "vertex_ai":
        if not cfg.google_cloud_project or not cfg.agent_engine_id:
            raise ValueError(
                "SESSION_BACKEND=vertex_ai requires GOOGLE_CLOUD_PROJECT and AGENT_ENGINE_ID."
            )
        logger.info(
            "session_service_initialized",
            backend="vertex_ai",
            location=cfg.agent_engine_location,
        )
        return VertexAiSessionService(
            project=cfg.google_cloud_project,
            location=cfg.agent_engine_location,
            agent_engine_id=cfg.agent_engine_id,
        )

    cfg.ensure_local_data_dirs()
    logger.info(
        "session_service_initialized",
        backend="database",
        dialect=cfg.database_url.split(":", 1)[0],
    )
    return DatabaseSessionService(db_url=cfg.database_url)


def create_memory_service(settings: AgentSettings | None = None) -> BaseMemoryService:
    """Instantiate the configured persistent ADK memory service."""
    cfg = settings or get_settings()
    if cfg.memory_backend == "vertex_ai":
        if not cfg.google_cloud_project or not cfg.agent_engine_id:
            raise ValueError(
                "MEMORY_BACKEND=vertex_ai requires GOOGLE_CLOUD_PROJECT and AGENT_ENGINE_ID."
            )
        logger.info(
            "memory_service_initialized",
            backend="vertex_ai_memory_bank",
            location=cfg.agent_engine_location,
        )
        return VertexAiMemoryBankService(
            project=cfg.google_cloud_project,
            location=cfg.agent_engine_location,
            agent_engine_id=cfg.agent_engine_id,
        )

    cfg.ensure_local_data_dirs()
    logger.info("memory_service_initialized", backend="sqlite_vector")
    return SqliteVectorMemoryService(cfg.memory_store_path)


@lru_cache(maxsize=1)
def get_memory_service() -> BaseMemoryService:
    """Return the cached persistent memory service singleton."""
    return create_memory_service()


def reset_memory_service_cache() -> None:
    """Close and clear the cached memory service singleton (primarily for tests)."""
    if get_memory_service.cache_info().currsize > 0:
        svc = get_memory_service()
        if isinstance(svc, SqliteVectorMemoryService):
            svc.close()
    get_memory_service.cache_clear()
