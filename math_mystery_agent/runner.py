"""Factory for building a persistent ADK ``Runner`` with session and memory stores."""

from __future__ import annotations

from google.adk.apps import App
from google.adk.runners import Runner

from math_mystery_agent.agent import build_app
from math_mystery_agent.config import AgentSettings, get_settings
from math_mystery_agent.memory.persistence import (
    create_session_service,
    get_memory_service,
)


def create_runner(
    *,
    settings: AgentSettings | None = None,
    adk_app: App | None = None,
) -> Runner:
    """Create a ``Runner`` wired to persistent session and memory backends."""
    cfg = settings or get_settings()
    cfg.ensure_local_data_dirs()
    resolved_app = adk_app or build_app(cfg)
    return Runner(
        app=resolved_app,
        session_service=create_session_service(cfg),
        memory_service=get_memory_service(),
        auto_create_session=True,
    )
