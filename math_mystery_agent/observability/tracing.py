"""OpenTelemetry distributed tracing setup and trace-context helpers.

Links spans end-to-end from user query -> coordinator -> sub-agents -> tools ->
guardrails -> async memory/database operations -> final answer. Supports Google
Cloud Trace, standard OTLP HTTP (including Google Cloud Telemetry API), console,
in-memory (for tests), and silent local tracing (which still issues valid trace
and span IDs for structured log correlation).
"""

from __future__ import annotations

from typing import Any

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    ConsoleSpanExporter,
    SimpleSpanProcessor,
)
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from math_mystery_agent.config import AgentSettings, get_settings

_provider: TracerProvider | None = None
_memory_exporter: InMemorySpanExporter | None = None


def configure_tracing(
    settings: AgentSettings | None = None,
    *,
    force: bool = False,
) -> TracerProvider:
    """Initialize and return the OpenTelemetry ``TracerProvider``.

    Args:
        settings: Optional ``AgentSettings`` override.
        force: When True, build a fresh provider (used in isolated tests).

    Returns:
        The active ``TracerProvider``.
    """
    global _provider, _memory_exporter
    if _provider is not None and not force:
        return _provider

    cfg = settings or get_settings()
    resource = Resource.create(
        {
            "service.name": cfg.service_name,
            "service.version": cfg.service_version,
            "deployment.environment": cfg.environment,
            "agent.app_name": cfg.app_name,
        }
    )
    provider = TracerProvider(resource=resource)
    _memory_exporter = None

    if cfg.otel_exporter == "memory":
        _memory_exporter = InMemorySpanExporter()
        provider.add_span_processor(SimpleSpanProcessor(_memory_exporter))
    elif cfg.otel_exporter == "console":
        provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
    elif cfg.otel_exporter == "otlp":
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        kwargs: dict[str, Any] = {}
        if cfg.otel_exporter_otlp_endpoint:
            kwargs["endpoint"] = cfg.otel_exporter_otlp_endpoint
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(**kwargs)))
    elif cfg.otel_exporter == "gcp":
        from opentelemetry.exporter.cloud_trace import CloudTraceSpanExporter

        gcp_kwargs: dict[str, Any] = {}
        if cfg.google_cloud_project:
            gcp_kwargs["project_id"] = cfg.google_cloud_project
        provider.add_span_processor(BatchSpanProcessor(CloudTraceSpanExporter(**gcp_kwargs)))

    # Register globally once; OpenTelemetry warns if set_tracer_provider is called repeatedly.
    if not isinstance(trace.get_tracer_provider(), TracerProvider):
        trace.set_tracer_provider(provider)

    _provider = provider
    return provider


def get_tracer(name: str = "math_mystery_agent") -> trace.Tracer:
    """Return a tracer backed by the configured ``TracerProvider``."""
    provider = _provider or configure_tracing()
    return provider.get_tracer(name)


def get_in_memory_span_exporter() -> InMemorySpanExporter | None:
    """Return the active ``InMemorySpanExporter`` when ``OTEL_EXPORTER=memory``."""
    return _memory_exporter


def get_current_trace_context(project_id: str | None = None) -> dict[str, str]:
    """Extract active ``trace_id`` and ``span_id`` for structured log correlation."""
    span = trace.get_current_span()
    ctx = span.get_span_context()
    if not ctx or not ctx.is_valid:
        return {}

    trace_id = f"{ctx.trace_id:032x}"
    span_id = f"{ctx.span_id:016x}"
    fields = {
        "trace_id": trace_id,
        "span_id": span_id,
        "logging.googleapis.com/spanId": span_id,
    }
    if project_id:
        fields["logging.googleapis.com/trace"] = f"projects/{project_id}/traces/{trace_id}"
    return fields


def shutdown_tracing() -> None:
    """Flush and shut down the active tracer provider if initialized."""
    global _provider
    if _provider is not None:
        _provider.shutdown()
        _provider = None
