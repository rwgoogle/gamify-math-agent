"""Centralized, typed runtime configuration for Starlight Clue Club."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from math_mystery_agent.secrets import SecretBackend, SecretProvider, hydrate_runtime_secrets

# Load a local, gitignored .env file if present without overriding explicit env vars.
load_dotenv(override=False)

DEFAULT_DATA_DIR = Path("./data")


class AgentSettings(BaseSettings):
    """Runtime settings loaded strictly from environment variables and defaults."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application identity (matches package directory for ADK Web / CLI discovery)
    app_name: str = "math_mystery_agent"
    service_name: str = "gamify-math-agent"
    service_version: str = "0.1.0"
    environment: Literal["local", "dev", "staging", "prod", "test"] = "local"

    # LLM backend (Google AI Studio locally, Vertex AI in production)
    google_genai_use_vertexai: bool = False
    google_cloud_project: str | None = None
    google_cloud_location: str = "global"
    agent_engine_id: str | None = None
    agent_engine_location: str = "us-central1"

    # Secret management
    secret_backend: SecretBackend = "auto"  # noqa: S105 - backend mode selector, not a secret
    secret_cache_ttl_seconds: int = Field(default=300, ge=0, le=3600)
    google_api_key_secret_id: str | None = None
    database_url_secret_id: str | None = None

    # Strategic 3-tier model routing
    model_lite: str = "gemini-3.5-flash-lite"
    model_fast: str = "gemini-3.8-flash"
    model_reasoning: str = "gemini-3.1-pro-preview"
    ai_studio_free_tier: bool = False

    # Readability target (Flesch-Kincaid Grade Level for Grades 6-8)
    fk_min_grade: float = Field(default=6.0, ge=1.0, le=12.0)
    fk_max_grade: float = Field(default=8.5, ge=1.0, le=12.0)
    readability_max_iterations: int = Field(default=3, ge=1, le=5)

    # Context compaction & caching
    compaction_interval: int = Field(default=6, ge=2, le=50)
    compaction_overlap_size: int = Field(default=2, ge=0, le=10)
    max_context_tokens: int = Field(default=12000, ge=1000, le=500000)
    sliding_window_keep_turns: int = Field(default=8, ge=2, le=40)
    enable_context_caching: bool = False
    context_cache_ttl_seconds: int = Field(default=1800, ge=60, le=86400)
    context_cache_min_tokens: int = Field(default=2048, ge=256, le=65536)

    # Persistent session, case, and memory backends
    session_backend: Literal["database", "vertex_ai"] = "database"
    memory_backend: Literal["sqlite_vector", "vertex_ai"] = "sqlite_vector"
    database_url: str = "sqlite+aiosqlite:///./data/starlight_sessions.db"
    case_store_path: str = "./data/starlight_cases.db"
    memory_store_path: str = "./data/starlight_memory.db"
    async_memory_max_concurrency: int = Field(default=4, ge=1, le=32)

    # Guardrails & PII redaction
    enable_cloud_dlp: bool = False
    cloud_dlp_location: str = "global"
    cloud_dlp_deidentify_template: str | None = None
    enable_model_armor: bool = False
    model_armor_location: str = "us-central1"
    model_armor_template_id: str | None = None
    max_user_input_chars: int = Field(default=2000, ge=100, le=10000)

    # Observability & tracing
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    otel_exporter: Literal["none", "console", "otlp", "gcp", "memory"] = "none"
    otel_exporter_otlp_endpoint: str | None = None

    def ensure_local_data_dirs(self) -> None:
        """Create parent directories for local SQLite databases when needed."""
        for raw_path in (self.case_store_path, self.memory_store_path):
            if raw_path and raw_path != ":memory:":
                Path(raw_path).expanduser().parent.mkdir(parents=True, exist_ok=True)
        if self.database_url.startswith("sqlite") and ":memory:" not in self.database_url:
            _, _, suffix = self.database_url.partition(":///")
            if suffix:
                Path(suffix).expanduser().parent.mkdir(parents=True, exist_ok=True)

    def build_secret_provider(self) -> SecretProvider:
        """Create a ``SecretProvider`` configured from these settings."""
        return SecretProvider(
            project_id=self.google_cloud_project,
            backend=self.secret_backend,
            cache_ttl_seconds=self.secret_cache_ttl_seconds,
        )


@lru_cache(maxsize=1)
def get_settings() -> AgentSettings:
    """Return the cached ``AgentSettings`` instance and hydrate configured secrets."""
    settings = AgentSettings()
    provider = settings.build_secret_provider()
    hydrate_runtime_secrets(provider, use_vertex_ai=settings.google_genai_use_vertexai)
    # Re-read database_url if Secret Manager injected it into os.environ.
    if settings.database_url_secret_id:
        settings = AgentSettings()
    return settings


def reset_settings_cache() -> None:
    """Clear the cached settings singleton (primarily for tests)."""
    get_settings.cache_clear()
