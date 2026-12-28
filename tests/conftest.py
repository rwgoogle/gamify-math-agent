"""Shared pytest fixtures and lightweight ADK context doubles for offline tests."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from google.adk.events.event_actions import EventActions
from google.adk.sessions.session import Session
from google.adk.tools.tool_confirmation import ToolConfirmation

from math_mystery_agent.config import reset_settings_cache
from math_mystery_agent.memory.async_memory import reset_memory_consolidator_cache
from math_mystery_agent.memory.case_store import reset_case_store_cache
from math_mystery_agent.memory.persistence import reset_memory_service_cache
from math_mystery_agent.observability.pii_redaction import reset_pii_redactor_cache


@dataclass
class FakeToolContext:
    """Minimal ``ToolContext`` stand-in for deterministic unit tests."""

    state: dict[str, Any] = field(default_factory=dict)
    user_id: str = "test-player"
    session_id: str = "test-session"
    app_name: str = "math_mystery_agent"
    agent_name: str = "starlight_mystery_coordinator"
    invocation_id: str = "inv-test-1"
    function_call_id: str = "call-test-1"
    tool_confirmation: ToolConfirmation | None = None
    actions: EventActions = field(default_factory=EventActions)
    confirmation_requests: list[dict[str, Any]] = field(default_factory=list)

    @property
    def session(self) -> Session:
        return Session(
            id=self.session_id,
            app_name=self.app_name,
            user_id=self.user_id,
            state=self.state,
        )

    def request_confirmation(
        self,
        *,
        hint: str | None = None,
        payload: Any | None = None,
    ) -> None:
        self.confirmation_requests.append({"hint": hint, "payload": payload})


@dataclass
class FakeInvocationContext:
    """Minimal ``InvocationContext`` stand-in for plugin and presenter tests."""

    session: Session
    invocation_id: str = "inv-test-1"


@dataclass
class FakeCallbackContext:
    """Minimal ``CallbackContext`` stand-in for plugin tests."""

    agent_name: str = "starlight_mystery_coordinator"
    invocation_id: str = "inv-test-1"
    state: dict[str, Any] = field(default_factory=dict)


@pytest.fixture(autouse=True)
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """Point all SQLite stores to ``tmp_path`` and reset cached singletons."""
    monkeypatch.setenv("ENVIRONMENT", "test")
    monkeypatch.setenv("SECRET_BACKEND", "env")
    monkeypatch.setenv("SESSION_BACKEND", "database")
    monkeypatch.setenv("MEMORY_BACKEND", "sqlite_vector")
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path / 'sessions.db'}")
    monkeypatch.setenv("CASE_STORE_PATH", str(tmp_path / "cases.db"))
    monkeypatch.setenv("MEMORY_STORE_PATH", str(tmp_path / "memory.db"))
    monkeypatch.setenv("ENABLE_CLOUD_DLP", "false")
    monkeypatch.setenv("ENABLE_MODEL_ARMOR", "false")
    monkeypatch.setenv("AI_STUDIO_FREE_TIER", "false")
    monkeypatch.setenv("OTEL_EXPORTER", "memory")
    monkeypatch.delenv("GOOGLE_API_KEY_SECRET_ID", raising=False)
    monkeypatch.delenv("DATABASE_URL_SECRET_ID", raising=False)

    reset_case_store_cache()
    reset_memory_service_cache()
    reset_memory_consolidator_cache()
    reset_pii_redactor_cache()
    reset_settings_cache()

    yield tmp_path

    reset_case_store_cache()
    reset_memory_service_cache()
    reset_memory_consolidator_cache()
    reset_pii_redactor_cache()
    reset_settings_cache()
