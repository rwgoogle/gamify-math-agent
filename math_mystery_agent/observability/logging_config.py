"""Structured JSON logging powered by structlog with trace correlation and PII scrubbing.

Every log record is emitted as a single-line JSON object containing:
- ``timestamp`` (ISO-8601 UTC)
- ``severity`` (Google Cloud Logging compatible: DEBUG/INFO/WARNING/ERROR)
- ``service``, ``version``, ``environment``
- ``trace_id`` / ``span_id`` (and ``logging.googleapis.com/*`` when a span is active)
- Context-bound metadata (``session_id``, ``user_id``, ``agent_name``, ``correlation_id``)
- Automatically PII-redacted values across all event fields
"""

from __future__ import annotations

import logging
import sys
from collections.abc import MutableMapping
from typing import Any, cast

import structlog

from math_mystery_agent.config import AgentSettings, get_settings
from math_mystery_agent.observability.pii_redaction import get_pii_redactor
from math_mystery_agent.observability.tracing import get_current_trace_context

_configured = False
_METADATA_KEYS_SKIP_REDACT: frozenset[str] = frozenset(
    {
        "timestamp",
        "level",
        "severity",
        "logger",
        "service",
        "version",
        "environment",
        "trace_id",
        "span_id",
        "logging.googleapis.com/trace",
        "logging.googleapis.com/spanId",
    }
)


def _add_service_and_trace_metadata(
    settings: AgentSettings,
) -> structlog.types.Processor:
    def _processor(
        _logger: Any,
        _method_name: str,
        event_dict: MutableMapping[str, Any],
    ) -> MutableMapping[str, Any]:
        level = str(event_dict.get("level", "info")).upper()
        event_dict["severity"] = level
        event_dict.setdefault("service", settings.service_name)
        event_dict.setdefault("version", settings.service_version)
        event_dict.setdefault("environment", settings.environment)
        for key, value in get_current_trace_context(settings.google_cloud_project).items():
            event_dict.setdefault(key, value)
        return event_dict

    return _processor


def _redact_pii_processor(
    _logger: Any,
    _method_name: str,
    event_dict: MutableMapping[str, Any],
) -> MutableMapping[str, Any]:
    """Scrub PII and secrets from every structured log field before JSON rendering."""
    redactor = get_pii_redactor()
    for key in list(event_dict.keys()):
        if key in _METADATA_KEYS_SKIP_REDACT:
            continue
        event_dict[key] = redactor.redact_value(
            {key: event_dict[key]},
            use_cloud_dlp=False,
        )[key]
    return event_dict


def configure_logging(
    settings: AgentSettings | None = None,
    *,
    force: bool = False,
    stream: Any | None = None,
) -> None:
    """Configure ``structlog`` and stdlib logging to emit PII-scrubbed JSON lines."""
    global _configured
    if _configured and not force:
        return

    cfg = settings or get_settings()
    numeric_level = getattr(logging, cfg.log_level.upper(), logging.INFO)
    target_stream = stream if stream is not None else sys.stderr

    shared_processors: list[structlog.types.Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        _add_service_and_trace_metadata(cfg),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
        _redact_pii_processor,
    ]

    structlog.configure(
        processors=[
            *shared_processors,
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=not force,
    )

    formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=shared_processors,
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            structlog.processors.JSONRenderer(sort_keys=True),
        ],
    )

    handler = logging.StreamHandler(target_stream)
    handler.setFormatter(formatter)

    pkg_logger = logging.getLogger("math_mystery_agent")
    pkg_logger.handlers.clear()
    pkg_logger.addHandler(handler)
    pkg_logger.setLevel(numeric_level)
    pkg_logger.propagate = False

    _configured = True


def get_logger(name: str = "math_mystery_agent") -> structlog.stdlib.BoundLogger:
    """Return a structured JSON logger scoped under ``math_mystery_agent``."""
    if not _configured:
        configure_logging()
    logger_name = name if name.startswith("math_mystery_agent") else f"math_mystery_agent.{name}"
    return cast(structlog.stdlib.BoundLogger, structlog.get_logger(logger_name))
