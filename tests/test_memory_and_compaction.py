"""Tests for persistent sessions, vector memory, async consolidation, and compaction."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

from google.adk.events.event import Event
from google.adk.memory.base_memory_service import BaseMemoryService, SearchMemoryResponse
from google.adk.sessions.session import Session
from google.genai import types

from math_mystery_agent.config import AgentSettings
from math_mystery_agent.memory.async_memory import AsyncMemoryConsolidator
from math_mystery_agent.memory.compaction import (
    build_context_cache_config,
    build_events_compaction_config,
    compact_contents_sliding_window,
)
from math_mystery_agent.memory.persistence import (
    SqliteVectorMemoryService,
    create_session_service,
)


async def test_database_session_service_persists_across_instances(tmp_path: Path) -> None:
    db_url = f"sqlite+aiosqlite:///{tmp_path / 'persist_sessions.db'}"
    cfg = AgentSettings(session_backend="database", database_url=db_url)

    svc1 = create_session_service(cfg)
    created = await svc1.create_session(
        app_name="math_mystery_agent",
        user_id="player-1",
        session_id="sess-1",
        state={"active_case_id": "case-abc", "total_score": 210},
    )
    assert created.state["total_score"] == 210

    # Re-open a brand-new service instance pointing at the same SQLite file.
    svc2 = create_session_service(cfg)
    reloaded = await svc2.get_session(
        app_name="math_mystery_agent",
        user_id="player-1",
        session_id="sess-1",
    )
    assert reloaded is not None
    assert reloaded.state["active_case_id"] == "case-abc"
    assert reloaded.state["total_score"] == 210


async def test_sqlite_vector_memory_persists_and_redacts_pii(tmp_path: Path) -> None:
    mem_path = str(tmp_path / "vec_mem.db")
    svc = SqliteVectorMemoryService(mem_path)
    _, redacted = await svc.store_note(
        app_name="math_mystery_agent",
        user_id="u1",
        text="Loves piano fractions! Contact me at maya.real@example.com or 415-555-0144.",
    )
    assert redacted is True
    await svc.store_note(
        app_name="math_mystery_agent",
        user_id="u1",
        text="Mastered coordinate geometry reflections on the ice skating rink.",
    )
    svc.close()

    # Verify raw database bytes do not contain the email or phone number.
    raw_bytes = Path(mem_path).read_bytes()
    assert b"maya.real@example.com" not in raw_bytes
    assert b"555-0144" not in raw_bytes

    # Re-open and verify cosine-similarity ranking.
    svc2 = SqliteVectorMemoryService(mem_path)
    res = await svc2.search_memory(
        app_name="math_mystery_agent",
        user_id="u1",
        query="ice skating coordinate geometry",
    )
    assert len(res.memories) == 2
    top_text = res.memories[0].content.parts[0].text  # type: ignore[index]
    assert "ice skating" in (top_text or "")
    svc2.close()


class _SlowMemoryService(BaseMemoryService):
    def __init__(self, *, delay: float = 0.15, fail: bool = False) -> None:
        self.delay = delay
        self.fail = fail
        self.saved_sessions: list[Session] = []

    async def add_session_to_memory(self, session: Session) -> None:
        await asyncio.sleep(self.delay)
        if self.fail:
            raise RuntimeError("simulated transient memory backend failure")
        self.saved_sessions.append(session)

    async def search_memory(
        self,
        *,
        app_name: str,
        user_id: str,
        query: str,
    ) -> SearchMemoryResponse:
        return SearchMemoryResponse(memories=[])


async def test_async_memory_consolidator_is_non_blocking_and_isolates_errors() -> None:
    slow = _SlowMemoryService(delay=0.15)
    consolidator = AsyncMemoryConsolidator(memory_service=slow, max_concurrency=2)
    session = Session(
        id="s-async",
        app_name="math_mystery_agent",
        user_id="u-async",
        state={"user:favorite_theme": "kpop"},
        events=[
            Event(
                author="user",
                content=types.Content(
                    role="user",
                    parts=[
                        types.Part.from_text(
                            text="My email is secret@example.com and I like K-pop!"
                        )
                    ],
                ),
            )
        ],
    )

    t0 = time.perf_counter()
    task = consolidator.schedule_session_consolidation(session)
    elapsed = time.perf_counter() - t0
    assert task is not None
    assert elapsed < 0.05  # Returns immediately without blocking the UI turn.
    assert len(slow.saved_sessions) == 0

    await consolidator.drain(timeout=2.0)
    assert len(slow.saved_sessions) == 1
    saved_text = slow.saved_sessions[0].events[0].content.parts[0].text  # type: ignore[union-attr,index]
    assert "secret@example.com" not in (saved_text or "")
    assert consolidator.metrics().completed == 1
    assert consolidator.metrics().failed == 0

    # Failure in background task must not crash the caller.
    failing = AsyncMemoryConsolidator(memory_service=_SlowMemoryService(delay=0.01, fail=True))
    failing.schedule_session_consolidation(session)
    await failing.drain(timeout=2.0)
    assert failing.metrics().failed == 1


def test_sliding_window_compaction_preserves_function_pairs_and_redacts() -> None:
    long_chunk = "Starlight showcase clue discussion " * 12
    contents: list[types.Content] = [
        types.Content(
            role="user",
            parts=[types.Part.from_text(text=f"Email kid@example.com {long_chunk}")],
        ),
        *[
            types.Content(
                role="model" if i % 2 else "user",
                parts=[types.Part.from_text(text=f"Turn {i}: {long_chunk}")],
            )
            for i in range(6)
        ],
        types.Content(
            role="model",
            parts=[
                types.Part(
                    function_call=types.FunctionCall(
                        name="verify_mystery_clue_answer", args={"student_answer": "1/2"}
                    )
                )
            ],
        ),
        types.Content(
            role="user",
            parts=[
                types.Part(
                    function_response=types.FunctionResponse(
                        name="verify_mystery_clue_answer", response={"status": "success"}
                    )
                )
            ],
        ),
        types.Content(role="user", parts=[types.Part.from_text(text="What is next?")]),
    ]

    compacted, stats = compact_contents_sliding_window(
        contents,
        max_tokens=200,
        keep_recent_turns=2,
    )
    assert stats.compacted is True
    assert stats.estimated_tokens_after < stats.estimated_tokens_before
    recap_text = compacted[0].parts[0].text or ""  # type: ignore[index]
    assert "kid@example.com" not in recap_text
    assert "[REDACTED_EMAIL_ADDRESS]" in recap_text
    # The function_call must remain immediately before the function_response.
    assert compacted[1].parts[0].function_call is not None  # type: ignore[index]
    assert compacted[2].parts[0].function_response is not None  # type: ignore[index]


def test_adk_compaction_and_context_cache_configs() -> None:
    cfg = AgentSettings(
        enable_context_caching=True, compaction_interval=5, compaction_overlap_size=2
    )
    ecc = build_events_compaction_config(cfg)
    assert ecc.compaction_interval == 5
    assert ecc.overlap_size == 2
    assert ecc.token_threshold == cfg.max_context_tokens

    ccc = build_context_cache_config(cfg)
    assert ccc is not None
    assert ccc.min_tokens == cfg.context_cache_min_tokens
    assert build_context_cache_config(AgentSettings(enable_context_caching=False)) is None
