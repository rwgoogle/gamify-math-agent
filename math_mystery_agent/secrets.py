"""Secure secret resolution backed by Google Cloud Secret Manager with env fallback.

No API keys, database passwords, or tokens are ever hardcoded in this repository.
In production on Google Cloud, secrets are fetched from Secret Manager using
Application Default Credentials (ADC) and cached briefly in memory. For local
development (such as Google AI Studio), secrets fall back to process environment
variables loaded from a gitignored ``.env`` file.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import SecretStr

SecretBackend = Literal["auto", "secret_manager", "env"]


@dataclass(frozen=True)
class _CachedSecret:
    value: SecretStr
    expires_at: float


class SecretResolutionError(RuntimeError):
    """Raised when a required secret cannot be resolved from any allowed source."""


class SecretProvider:
    """Resolves application secrets from Google Cloud Secret Manager or env vars.

    Values are returned as ``pydantic.SecretStr`` so accidental string formatting
    or structured logging never reveals raw secret material.
    """

    def __init__(
        self,
        *,
        project_id: str | None = None,
        backend: SecretBackend = "auto",
        cache_ttl_seconds: int = 300,
        client: Any | None = None,
    ) -> None:
        self._project_id = project_id or os.getenv("GOOGLE_CLOUD_PROJECT") or None
        self._backend = backend
        self._cache_ttl_seconds = max(0, cache_ttl_seconds)
        self._client = client
        self._cache: dict[str, _CachedSecret] = {}
        self._lock = threading.Lock()

    def _get_client(self) -> Any:
        if self._client is None:
            from google.cloud import secretmanager

            self._client = secretmanager.SecretManagerServiceClient()
        return self._client

    def _build_resource_name(self, secret_id: str, version: str = "latest") -> str:
        if secret_id.startswith("projects/"):
            return secret_id if "/versions/" in secret_id else f"{secret_id}/versions/{version}"
        if not self._project_id:
            raise SecretResolutionError(
                f"Cannot resolve Secret Manager secret '{secret_id}' without GOOGLE_CLOUD_PROJECT."
            )
        return f"projects/{self._project_id}/secrets/{secret_id}/versions/{version}"

    def _fetch_from_secret_manager(self, secret_id: str, version: str = "latest") -> SecretStr:
        resource_name = self._build_resource_name(secret_id, version=version)
        now = time.monotonic()
        with self._lock:
            cached = self._cache.get(resource_name)
            if cached is not None and cached.expires_at > now:
                return cached.value

        client = self._get_client()
        response = client.access_secret_version(request={"name": resource_name})
        payload = response.payload.data.decode("utf-8").strip()
        if not payload:
            raise SecretResolutionError(
                f"Secret Manager resource '{resource_name}' returned an empty payload."
            )
        wrapped = SecretStr(payload)
        with self._lock:
            self._cache[resource_name] = _CachedSecret(
                value=wrapped,
                expires_at=now + self._cache_ttl_seconds,
            )
        return wrapped

    def get_secret(
        self,
        *,
        env_var: str,
        secret_id: str | None = None,
        version: str = "latest",
        fallback_env_vars: tuple[str, ...] = (),
        required: bool = False,
    ) -> SecretStr | None:
        """Resolve a secret according to the configured backend policy.

        Args:
            env_var: Primary environment variable name (e.g., ``GOOGLE_API_KEY``).
            secret_id: Optional Secret Manager secret ID or full resource name.
                Can also be supplied via ``<env_var>_SECRET_ID``.
            version: Secret Manager version alias or number (defaults to ``latest``).
            fallback_env_vars: Additional environment variable names checked in
                order when ``env_var`` is unset (e.g., ``("GEMINI_API_KEY",)``).
            required: When True, raise ``SecretResolutionError`` if unavailable.

        Returns:
            A ``SecretStr`` containing the resolved value, or ``None`` if optional
            and unset.
        """
        resolved_secret_id = secret_id or os.getenv(f"{env_var}_SECRET_ID") or None

        if self._backend == "secret_manager":
            if not resolved_secret_id:
                raise SecretResolutionError(
                    f"SECRET_BACKEND=secret_manager requires a secret ID for '{env_var}'."
                )
            try:
                return self._fetch_from_secret_manager(resolved_secret_id, version=version)
            except SecretResolutionError:
                raise
            except Exception as exc:
                raise SecretResolutionError(
                    f"Failed to read secret '{resolved_secret_id}' from Secret Manager: "
                    f"{type(exc).__name__}."
                ) from exc

        if (
            self._backend == "auto"
            and resolved_secret_id
            and (self._project_id or resolved_secret_id.startswith("projects/"))
        ):
            try:
                return self._fetch_from_secret_manager(resolved_secret_id, version=version)
            except Exception as exc:
                # Fall through to local environment injection when running in auto mode.
                logging.getLogger("math_mystery_agent.secrets").debug(
                    "secret_manager_auto_fallback for %s (%s)",
                    env_var,
                    type(exc).__name__,
                )

        for candidate in (env_var, *fallback_env_vars):
            raw = os.getenv(candidate, "").strip()
            if raw:
                return SecretStr(raw)

        if required:
            raise SecretResolutionError(
                f"Required secret '{env_var}' is not configured. Set {env_var} in your "
                "local .env file or configure Google Cloud Secret Manager with "
                f"{env_var}_SECRET_ID and GOOGLE_CLOUD_PROJECT."
            )
        return None

    def clear_cache(self) -> None:
        """Evict all cached secret values from memory."""
        with self._lock:
            self._cache.clear()


def hydrate_runtime_secrets(provider: SecretProvider, *, use_vertex_ai: bool) -> dict[str, bool]:
    """Populate expected SDK environment variables from Secret Manager if needed.

    The Google GenAI and ADK SDKs read ``GOOGLE_API_KEY`` when running against
    Google AI Studio. When ``use_vertex_ai`` is True, authentication uses ADC
    and no API key is injected.

    Returns:
        A mapping of secret names to booleans indicating whether each was loaded
        (never the secret values themselves).
    """
    status: dict[str, bool] = {"google_api_key": False, "database_url": False}

    if not use_vertex_ai:
        api_key = provider.get_secret(
            env_var="GOOGLE_API_KEY",
            fallback_env_vars=("GEMINI_API_KEY",),
            required=False,
        )
        if api_key is not None:
            os.environ["GOOGLE_API_KEY"] = api_key.get_secret_value()
            status["google_api_key"] = True

    db_url = provider.get_secret(
        env_var="DATABASE_URL",
        required=False,
    )
    if db_url is not None:
        os.environ["DATABASE_URL"] = db_url.get_secret_value()
        status["database_url"] = True

    return status
