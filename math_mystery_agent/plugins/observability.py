"""ADK plugin for Intent-vs-Outcome structured JSON logging and OpenTelemetry tracing.

Links spans from user query -> agent -> tool -> answer, and explicitly records:
- ``agent_intent`` before an agent executes, paired with ``agent_outcome`` after.
- ``tool_intent`` (intended action + PII-redacted arguments) *before* execution,
  paired with ``tool_outcome`` (actual status, ``intent_fulfilled``, duration,
  and PII-redacted summary) *after* execution or on exception.
"""

from __future__ import annotations

import contextlib
import time
import uuid
from dataclasses import dataclass
from typing import Any

from google.adk.agents.base_agent import BaseAgent
from google.adk.agents.callback_context import CallbackContext
from google.adk.agents.invocation_context import InvocationContext
from google.adk.plugins.base_plugin import BasePlugin
from google.adk.tools.base_tool import BaseTool
from google.adk.tools.tool_context import ToolContext
from google.genai import types
from opentelemetry import context as otel_context
from opentelemetry import trace

from math_mystery_agent.observability.logging_config import get_logger
from math_mystery_agent.observability.pii_redaction import PiiRedactor, get_pii_redactor
from math_mystery_agent.observability.tracing import get_tracer
from math_mystery_agent.tools.hitl_tools import HITL_TOOL_NAMES

logger = get_logger("plugins.observability")


@dataclass
class _ActiveExecution:
    correlation_id: str
    intended_action: str
    started_at: float
    span: trace.Span
    token: object | None = None


def _summarize_result(result: Any, redactor: PiiRedactor) -> dict[str, Any]:
    if not isinstance(result, dict):
        return {"value_type": type(result).__name__}
    keep_keys = (
        "status",
        "error_code",
        "case_id",
        "chapter_number",
        "topic",
        "is_correct",
        "points_awarded",
        "total_score",
        "streak",
        "hint_level",
        "flesch_kincaid_grade",
        "readability_status",
        "in_target_range",
        "loop_exited",
        "verdict_correct",
        "detective_badge",
        "case_cleared",
        "memories_cleared",
        "pii_redacted",
        "recommend_tutor_escalation",
        "error",
    )
    compact = {k: result[k] for k in keep_keys if k in result}
    return dict(redactor.redact_value(compact, use_cloud_dlp=False))


def _classify_tool_outcome(result: Any) -> tuple[str, bool]:
    if not isinstance(result, dict):
        return "success", True
    status = str(result.get("status", "")).lower()
    if status in {"success", "approved"}:
        return status, True
    if status == "pending_confirmation":
        return "pending_confirmation", False
    if status == "cancelled":
        return "cancelled_by_human", False
    if status == "error":
        return "error", False
    err_msg = str(result.get("error", "")).lower()
    if "requires confirmation" in err_msg:
        return "pending_confirmation", False
    if "rejected" in err_msg:
        return "cancelled_by_human", False
    if err_msg:
        return "error", False
    return "success", True


class IntentOutcomeObservabilityPlugin(BasePlugin):
    """Captures paired intent/outcome JSON logs and nested OpenTelemetry spans."""

    def __init__(self, *, redactor: PiiRedactor | None = None) -> None:
        super().__init__(name="starlight_intent_outcome_observability_plugin")
        self._redactor = redactor or get_pii_redactor()
        self._runs: dict[str, _ActiveExecution] = {}
        self._agents: dict[str, _ActiveExecution] = {}
        self._tools: dict[str, _ActiveExecution] = {}

    @staticmethod
    def _detach_safely(token: object | None) -> None:
        if token is None:
            return
        # Async task switches across ADK callbacks can outlive the original token.
        with contextlib.suppress(Exception):
            otel_context.detach(token)  # type: ignore[arg-type]

    @staticmethod
    def _tool_key(tool: BaseTool, tool_context: ToolContext) -> str:
        call_id = getattr(tool_context, "function_call_id", None)
        inv_id = getattr(tool_context, "invocation_id", "inv")
        return f"{inv_id}:{call_id or tool.name}"

    @staticmethod
    def _agent_key(agent: BaseAgent, callback_context: CallbackContext) -> str:
        return f"{callback_context.invocation_id}:{agent.name}"

    async def before_run_callback(
        self,
        *,
        invocation_context: InvocationContext,
    ) -> types.Content | None:
        tracer = get_tracer()
        inv_id = invocation_context.invocation_id
        span = tracer.start_span("mystery.invocation")
        span.set_attribute("mystery.invocation_id", inv_id)
        span.set_attribute("mystery.session_id", invocation_context.session.id)
        token = otel_context.attach(trace.set_span_in_context(span))
        corr_id = f"run-{uuid.uuid4().hex[:12]}"
        self._runs[inv_id] = _ActiveExecution(
            correlation_id=corr_id,
            intended_action="handle_player_turn",
            started_at=time.perf_counter(),
            span=span,
            token=token,
        )
        logger.info(
            "invocation_intent",
            correlation_id=corr_id,
            invocation_id=inv_id,
            session_id=invocation_context.session.id,
            intended_action="handle_player_turn",
        )
        return None

    async def after_run_callback(
        self,
        *,
        invocation_context: InvocationContext,
    ) -> None:
        inv_id = invocation_context.invocation_id
        entry = self._runs.pop(inv_id, None)
        if entry is None:
            return
        duration_ms = round((time.perf_counter() - entry.started_at) * 1000, 2)
        entry.span.set_attribute("mystery.duration_ms", duration_ms)
        entry.span.set_status(trace.StatusCode.OK)
        logger.info(
            "invocation_outcome",
            correlation_id=entry.correlation_id,
            invocation_id=inv_id,
            session_id=invocation_context.session.id,
            intended_action=entry.intended_action,
            actual_status="completed",
            intent_fulfilled=True,
            duration_ms=duration_ms,
        )
        entry.span.end()
        self._detach_safely(entry.token)

    async def before_agent_callback(
        self,
        *,
        agent: BaseAgent,
        callback_context: CallbackContext,
    ) -> types.Content | None:
        tracer = get_tracer()
        key = self._agent_key(agent, callback_context)
        model_attr = getattr(agent, "model", None)
        model_name = (
            model_attr
            if isinstance(model_attr, str)
            else str(getattr(model_attr, "model", "workflow"))
        )
        span = tracer.start_span(f"mystery.agent.{agent.name}")
        span.set_attribute("mystery.agent_name", agent.name)
        span.set_attribute("mystery.model", model_name)
        span.set_attribute("mystery.invocation_id", callback_context.invocation_id)
        token = otel_context.attach(trace.set_span_in_context(span))
        corr_id = f"agt-{uuid.uuid4().hex[:12]}"
        intended = f"execute_agent:{agent.name}"
        self._agents[key] = _ActiveExecution(
            correlation_id=corr_id,
            intended_action=intended,
            started_at=time.perf_counter(),
            span=span,
            token=token,
        )
        logger.info(
            "agent_intent",
            correlation_id=corr_id,
            invocation_id=callback_context.invocation_id,
            agent_name=agent.name,
            model=model_name,
            intended_action=intended,
        )
        return None

    async def after_agent_callback(
        self,
        *,
        agent: BaseAgent,
        callback_context: CallbackContext,
    ) -> types.Content | None:
        key = self._agent_key(agent, callback_context)
        entry = self._agents.pop(key, None)
        if entry is None:
            return None
        duration_ms = round((time.perf_counter() - entry.started_at) * 1000, 2)
        entry.span.set_attribute("mystery.duration_ms", duration_ms)
        entry.span.set_status(trace.StatusCode.OK)
        logger.info(
            "agent_outcome",
            correlation_id=entry.correlation_id,
            invocation_id=callback_context.invocation_id,
            agent_name=agent.name,
            intended_action=entry.intended_action,
            actual_status="completed",
            intent_fulfilled=True,
            duration_ms=duration_ms,
        )
        entry.span.end()
        self._detach_safely(entry.token)
        return None

    async def before_tool_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
    ) -> dict[str, Any] | None:
        tracer = get_tracer()
        key = self._tool_key(tool, tool_context)
        redacted_args = self._redactor.redact_value(tool_args, use_cloud_dlp=False)
        is_hitl = tool.name in HITL_TOOL_NAMES
        intended = f"invoke_tool:{tool.name}"
        corr_id = f"tool-{uuid.uuid4().hex[:12]}"

        span = tracer.start_span(f"mystery.tool.{tool.name}")
        span.set_attribute("mystery.tool_name", tool.name)
        span.set_attribute("mystery.correlation_id", corr_id)
        span.set_attribute("mystery.requires_hitl", is_hitl)
        span.set_attribute("mystery.intended_action", intended)
        span.set_attribute("mystery.arg_keys", ",".join(sorted(str(k) for k in tool_args)))
        token = otel_context.attach(trace.set_span_in_context(span))

        self._tools[key] = _ActiveExecution(
            correlation_id=corr_id,
            intended_action=intended,
            started_at=time.perf_counter(),
            span=span,
            token=token,
        )
        logger.info(
            "tool_intent",
            correlation_id=corr_id,
            invocation_id=getattr(tool_context, "invocation_id", None),
            agent_name=getattr(tool_context, "agent_name", None),
            tool_name=tool.name,
            intended_action=intended,
            requires_hitl=is_hitl,
            redacted_args=redacted_args,
        )
        return None

    async def after_tool_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
        result: dict[str, Any],
    ) -> dict[str, Any] | None:
        key = self._tool_key(tool, tool_context)
        entry = self._tools.pop(key, None)
        actual_status, fulfilled = _classify_tool_outcome(result)
        summary = _summarize_result(result, self._redactor)
        duration_ms = round((time.perf_counter() - entry.started_at) * 1000, 2) if entry else 0.0
        corr_id = entry.correlation_id if entry else f"tool-{uuid.uuid4().hex[:12]}"
        intended = entry.intended_action if entry else f"invoke_tool:{tool.name}"

        if entry is not None:
            entry.span.set_attribute("mystery.actual_status", actual_status)
            entry.span.set_attribute("mystery.intent_fulfilled", fulfilled)
            entry.span.set_attribute("mystery.duration_ms", duration_ms)
            if actual_status == "error":
                entry.span.set_status(
                    trace.StatusCode.ERROR, str(summary.get("error_code", "error"))
                )
            else:
                entry.span.set_status(trace.StatusCode.OK)

        logger.info(
            "tool_outcome",
            correlation_id=corr_id,
            invocation_id=getattr(tool_context, "invocation_id", None),
            agent_name=getattr(tool_context, "agent_name", None),
            tool_name=tool.name,
            intended_action=intended,
            actual_status=actual_status,
            intent_fulfilled=fulfilled,
            duration_ms=duration_ms,
            error_code=summary.get("error_code"),
            redacted_outcome=summary,
        )

        if entry is not None:
            entry.span.end()
            self._detach_safely(entry.token)
        return None

    async def on_tool_error_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
        error: Exception,
    ) -> dict[str, Any] | None:
        key = self._tool_key(tool, tool_context)
        entry = self._tools.pop(key, None)
        duration_ms = round((time.perf_counter() - entry.started_at) * 1000, 2) if entry else 0.0
        corr_id = entry.correlation_id if entry else f"tool-{uuid.uuid4().hex[:12]}"
        intended = entry.intended_action if entry else f"invoke_tool:{tool.name}"
        clean_err = self._redactor.redact_text(str(error), use_cloud_dlp=False).text

        if entry is not None:
            entry.span.set_attribute("mystery.actual_status", "exception")
            entry.span.set_attribute("mystery.intent_fulfilled", False)
            entry.span.set_attribute("mystery.duration_ms", duration_ms)
            entry.span.set_status(trace.StatusCode.ERROR, type(error).__name__)

        logger.error(
            "tool_outcome",
            correlation_id=corr_id,
            invocation_id=getattr(tool_context, "invocation_id", None),
            agent_name=getattr(tool_context, "agent_name", None),
            tool_name=tool.name,
            intended_action=intended,
            actual_status="exception",
            intent_fulfilled=False,
            duration_ms=duration_ms,
            error_type=type(error).__name__,
            redacted_error=clean_err,
        )

        if entry is not None:
            entry.span.end()
            self._detach_safely(entry.token)
        return None
