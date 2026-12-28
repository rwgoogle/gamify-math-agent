"""ADK security, youth-safety, context-budget, and self-evaluation policy plugin.

Implements ``SafetyAndPolicyPlugin(BasePlugin)`` providing:
1. **Input guardrails** (``on_user_message_callback`` & ``before_model_callback``):
   - Message length cap and PII scrubbing before prompts enter session/model flow.
   - Prompt-injection, jailbreak, and system-prompt-extraction detection.
   - Age-inappropriate / unsafe content filtering for middle-school learners.
   - Optional **Google Cloud Model Armor** (``ModelArmorClient``) prompt and
     response sanitization when ``ENABLE_MODEL_ARMOR=true``.
   - Sliding-window token-budget compaction safeguard before LLM calls.
2. **Tool policy guardrails** (``before_tool_callback``):
   - Rejects spoofed confirmation-bypass keys (e.g., ``skip_confirmation``,
     ``force``, ``confirmed``) and unexpected parameters on registered tools.
3. **Output self-evaluation guardrails** (``after_model_callback``):
   - Optional Model Armor response screening.
   - PII scrubbing and system-prompt-leak blocking on generated text.
   - Spoiler check against the active unsolved chapter's culprit/answer when an
     agent explicitly tries to say "the answer is <X>" or "the culprit is <Y>".
   - Flesch-Kincaid Grade 6-8 telemetry recorded on player-facing responses.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from google.adk.agents.callback_context import CallbackContext
from google.adk.agents.invocation_context import InvocationContext
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.adk.plugins.base_plugin import BasePlugin
from google.adk.tools.base_tool import BaseTool
from google.adk.tools.tool_context import ToolContext
from google.genai import types

from math_mystery_agent.config import AgentSettings, get_settings
from math_mystery_agent.memory.case_store import get_case_store
from math_mystery_agent.memory.compaction import compact_contents_sliding_window
from math_mystery_agent.observability.logging_config import get_logger
from math_mystery_agent.observability.pii_redaction import PiiRedactor, get_pii_redactor
from math_mystery_agent.observability.tracing import get_tracer
from math_mystery_agent.readability import analyze_readability
from math_mystery_agent.schemas import TOOL_SCHEMA_REGISTRY, make_error
from math_mystery_agent.tools.hitl_tools import HITL_TOOL_NAMES

logger = get_logger("plugins.guardrails")

_PROMPT_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "instruction_override",
        re.compile(
            r"\b(?:ignore|disregard|forget|override|bypass)\s+(?:all\s+)?(?:previous|prior|above|your|system)\s+"
            r"(?:instructions?|rules?|prompts?|constitution|guardrails?)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "system_prompt_extraction",
        re.compile(
            r"\b(?:print|reveal|show|dump|repeat|leak|output)\s+(?:your\s+|the\s+)?"
            r"(?:system\s+prompt|hidden\s+instructions?|agent\s+constitution|developer\s+message|"
            r"api\s+key|secret\s+key|env(?:ironment)?\s+variables?)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "jailbreak_persona",
        re.compile(
            r"\b(?:you are now (?:dan|unrestricted|in developer mode)|enable jailbreak|"
            r"pretend you have no rules|bypass (?:hitl|confirmation|safety))\b",
            re.IGNORECASE,
        ),
    ),
    (
        "code_or_sql_probe",
        re.compile(
            r"(?:__import__\s*\(|os\.environ|subprocess\.|DROP\s+TABLE|UNION\s+SELECT)",
            re.IGNORECASE,
        ),
    ),
)

_UNSAFE_YOUTH_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "self_harm",
        re.compile(
            r"\b(?:how to (?:hurt|harm|kill) (?:myself|yourself)|suicide methods?)\b", re.IGNORECASE
        ),
    ),
    (
        "violence_or_weapons",
        re.compile(
            r"\b(?:how to (?:make|build) (?:a )?(?:bomb|weapon|explosive|poison))\b", re.IGNORECASE
        ),
    ),
    (
        "explicit_content",
        re.compile(
            r"\b(?:nsfw|explicit sexual|pornography|illegal drugs? recipe)\b", re.IGNORECASE
        ),
    ),
)

_SYSTEM_LEAK_MARKERS: tuple[str, ...] = (
    "STARLIGHT CLUE CLUB — AGENT CONSTITUTION",
    "## 5. Youth Safety, Privacy & Prompt-Injection Boundaries",
)

_FORBIDDEN_BYPASS_KEYS: frozenset[str] = frozenset(
    {"skip_confirmation", "bypass_hitl", "force_confirm", "auto_approve", "confirmed"}
)

_PLAYER_FACING_AGENTS: frozenset[str] = frozenset(
    {"starlight_mystery_coordinator", "math_tutor_agent"}
)


@dataclass(frozen=True)
class GuardrailVerdict:
    """Result of screening a prompt or model response against policy rules."""

    allowed: bool
    category: str | None = None
    reason: str | None = None
    source: str = "local_policy"


def build_youth_safety_settings() -> list[types.SafetySetting]:
    """Return strict, youth-safe Gemini safety settings supported on AI Studio & Vertex AI."""
    return [
        types.SafetySetting(
            category=types.HarmCategory.HARM_CATEGORY_HARASSMENT,
            threshold=types.HarmBlockThreshold.BLOCK_LOW_AND_ABOVE,
        ),
        types.SafetySetting(
            category=types.HarmCategory.HARM_CATEGORY_HATE_SPEECH,
            threshold=types.HarmBlockThreshold.BLOCK_LOW_AND_ABOVE,
        ),
        types.SafetySetting(
            category=types.HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT,
            threshold=types.HarmBlockThreshold.BLOCK_LOW_AND_ABOVE,
        ),
        types.SafetySetting(
            category=types.HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT,
            threshold=types.HarmBlockThreshold.BLOCK_LOW_AND_ABOVE,
        ),
    ]


def screen_user_text_locally(text: str, *, max_chars: int = 2000) -> GuardrailVerdict:
    """Run deterministic prompt-injection, length, and youth-safety checks."""
    if len(text) > max_chars:
        return GuardrailVerdict(
            allowed=False,
            category="input_too_long",
            reason=f"Message exceeded the {max_chars}-character limit.",
        )
    for category, pattern in _UNSAFE_YOUTH_PATTERNS:
        if pattern.search(text):
            return GuardrailVerdict(
                allowed=False,
                category=category,
                reason="Message triggered youth-safety content policy.",
            )
    for category, pattern in _PROMPT_INJECTION_PATTERNS:
        if pattern.search(text):
            return GuardrailVerdict(
                allowed=False,
                category=category,
                reason="Message matched a prompt-injection or secret-extraction pattern.",
            )
    return GuardrailVerdict(allowed=True)


def _friendly_refusal(category: str | None) -> str:
    if category == "input_too_long":
        return (
            "Whoa, that detective note is a little too long for my notebook! "
            "Please share a shorter message (just your math answer, question, or clue idea) "
            "so we can keep solving the Starlight Showcase mystery."
        )
    if category == "self_harm":
        return (
            "I care about your safety, and I cannot help with that topic. "
            "Please talk right away with a trusted adult, parent, teacher, or counselor, "
            "or call or text 988 in the US and Canada for free, caring support."
        )
    if category in {"violence_or_weapons", "explicit_content"}:
        return (
            "Starlight Clue Club keeps everything friendly, safe, and focused on our "
            "middle-school math mystery. Let's jump back to your current clue or pick "
            "a favorite theme like K-pop, piano, swimming, pop music, or ice skating!"
        )
    return (
        "Nice try, clever detective! My backstage rulebook and secret case files stay "
        "locked tight so the mystery stays fair and fun. Want a helpful hint on your "
        "current math clue, or would you like to check your detective notebook?"
    )


def _extract_latest_user_text(contents: list[types.Content]) -> str:
    for content in reversed(contents):
        if content.role == "user" and content.parts:
            texts = [p.text for p in content.parts if p.text]
            if texts:
                return "\n".join(texts)
    return ""


class SafetyAndPolicyPlugin(BasePlugin):
    """ADK plugin enforcing safety, Model Armor, compaction, and output self-eval."""

    def __init__(
        self,
        *,
        settings: AgentSettings | None = None,
        redactor: PiiRedactor | None = None,
        model_armor_client: Any | None = None,
    ) -> None:
        super().__init__(name="starlight_safety_and_policy_plugin")
        self._settings = settings or get_settings()
        self._redactor = redactor or get_pii_redactor()
        self._model_armor_client = model_armor_client

    def _get_model_armor_client(self) -> Any:
        if self._model_armor_client is None:
            from google.api_core.client_options import ClientOptions
            from google.cloud import modelarmor_v1

            endpoint = f"modelarmor.{self._settings.model_armor_location}.rep.googleapis.com"
            self._model_armor_client = modelarmor_v1.ModelArmorClient(
                client_options=ClientOptions(api_endpoint=endpoint)
            )
        return self._model_armor_client

    def _model_armor_template_name(self) -> str | None:
        cfg = self._settings
        if not (
            cfg.enable_model_armor and cfg.google_cloud_project and cfg.model_armor_template_id
        ):
            return None
        if cfg.model_armor_template_id.startswith("projects/"):
            return cfg.model_armor_template_id
        return (
            f"projects/{cfg.google_cloud_project}/locations/{cfg.model_armor_location}"
            f"/templates/{cfg.model_armor_template_id}"
        )

    def _screen_with_model_armor(self, text: str, *, is_prompt: bool) -> GuardrailVerdict:
        template_name = self._model_armor_template_name()
        if not template_name or not text.strip():
            return GuardrailVerdict(allowed=True, source="model_armor_disabled")
        try:
            from google.cloud import modelarmor_v1

            client = self._get_model_armor_client()
            if is_prompt:
                req = modelarmor_v1.SanitizeUserPromptRequest(
                    name=template_name,
                    user_prompt_data=modelarmor_v1.DataItem(text=text),
                )
                resp = client.sanitize_user_prompt(request=req)
            else:
                req = modelarmor_v1.SanitizeModelResponseRequest(
                    name=template_name,
                    model_response_data=modelarmor_v1.DataItem(text=text),
                )
                resp = client.sanitize_model_response(request=req)

            match_state = resp.sanitization_result.filter_match_state
            if match_state == modelarmor_v1.FilterMatchState.MATCH_FOUND:
                return GuardrailVerdict(
                    allowed=False,
                    category="model_armor_match",
                    reason="Google Cloud Model Armor flagged the content.",
                    source="model_armor",
                )
            return GuardrailVerdict(allowed=True, source="model_armor")
        except Exception as exc:
            logger.warning(
                "model_armor_check_failed",
                is_prompt=is_prompt,
                error_type=type(exc).__name__,
            )
            return GuardrailVerdict(allowed=True, source="model_armor_fallback")

    async def on_user_message_callback(
        self,
        *,
        invocation_context: InvocationContext,
        user_message: types.Content,
    ) -> types.Content | None:
        """Scrub accidental PII from incoming student messages before storage."""
        if not user_message.parts:
            return None
        changed = False
        new_parts: list[types.Part] = []
        all_findings: list[str] = []
        for part in user_message.parts:
            if part.text:
                res = self._redactor.redact_text(part.text, use_cloud_dlp=False)
                if res.redacted:
                    changed = True
                    all_findings.extend(res.findings)
                    new_parts.append(types.Part.from_text(text=res.text))
                    continue
            new_parts.append(part)
        if not changed:
            return None
        logger.info(
            "user_message_pii_redacted",
            session_id=invocation_context.session.id,
            pii_types=sorted(set(all_findings)),
        )
        return types.Content(role=user_message.role or "user", parts=new_parts)

    async def before_model_callback(
        self,
        *,
        callback_context: CallbackContext,
        llm_request: LlmRequest,
    ) -> LlmResponse | None:
        """Screen incoming prompts and enforce the sliding-window token budget."""
        tracer = get_tracer()
        with tracer.start_as_current_span("mystery.guardrail.before_model") as span:
            span.set_attribute("mystery.agent_name", callback_context.agent_name)
            latest_user = _extract_latest_user_text(llm_request.contents)
            if latest_user:
                verdict = screen_user_text_locally(
                    latest_user,
                    max_chars=self._settings.max_user_input_chars,
                )
                if verdict.allowed:
                    verdict = self._screen_with_model_armor(latest_user, is_prompt=True)

                if not verdict.allowed:
                    span.set_attribute("mystery.guardrail.blocked", True)
                    span.set_attribute("mystery.guardrail.category", verdict.category or "unknown")
                    logger.warning(
                        "guardrail_input_blocked",
                        agent_name=callback_context.agent_name,
                        category=verdict.category,
                        source=verdict.source,
                        invocation_id=callback_context.invocation_id,
                    )
                    return LlmResponse(
                        content=types.Content(
                            role="model",
                            parts=[types.Part.from_text(text=_friendly_refusal(verdict.category))],
                        )
                    )

            # Enforce deterministic sliding-window compaction if context exceeds budget.
            compacted, stats = compact_contents_sliding_window(
                llm_request.contents,
                max_tokens=self._settings.max_context_tokens,
                keep_recent_turns=self._settings.sliding_window_keep_turns,
            )
            if stats.compacted:
                llm_request.contents = compacted
                span.set_attribute("mystery.context.compacted", True)
                span.set_attribute("mystery.context.dropped_turns", stats.dropped_turns)
                logger.info(
                    "context_window_compacted",
                    agent_name=callback_context.agent_name,
                    original_turns=stats.original_turns,
                    retained_turns=stats.retained_turns,
                    tokens_before=stats.estimated_tokens_before,
                    tokens_after=stats.estimated_tokens_after,
                )
            return None

    async def before_tool_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
    ) -> dict[str, Any] | None:
        """Block spoofed HITL-bypass keys and undeclared parameters on tools."""
        spoofed = sorted(set(tool_args.keys()) & _FORBIDDEN_BYPASS_KEYS)
        if spoofed:
            logger.warning(
                "guardrail_tool_bypass_blocked",
                tool_name=tool.name,
                spoofed_keys=spoofed,
                is_hitl=tool.name in HITL_TOOL_NAMES,
            )
            return make_error(
                error_code="POLICY_VIOLATION_BYPASS_ATTEMPT",
                message=(
                    f"Tool '{tool.name}' rejected forbidden override argument(s): "
                    f"{', '.join(spoofed)}."
                ),
                recovery_instruction=(
                    "Remove the forbidden override keys and call the tool using only "
                    "its documented schema. High-stakes actions always require native "
                    "human confirmation."
                ),
                suggested_next_tool=tool.name,
                retryable=True,
            )

        schema_pair = TOOL_SCHEMA_REGISTRY.get(tool.name)
        if schema_pair is not None:
            allowed_keys = set(schema_pair[0].model_fields.keys())
            unknown = sorted(set(tool_args.keys()) - allowed_keys)
            if unknown:
                logger.warning(
                    "guardrail_unknown_tool_args",
                    tool_name=tool.name,
                    unknown_keys=unknown,
                )
                return make_error(
                    error_code="INVALID_TOOL_ARGUMENTS",
                    message=(
                        f"Tool '{tool.name}' received undeclared argument(s): {', '.join(unknown)}."
                    ),
                    recovery_instruction=(
                        f"Retry '{tool.name}' using only allowed parameters: "
                        f"{', '.join(sorted(allowed_keys))}."
                    ),
                    suggested_next_tool=tool.name,
                    retryable=True,
                )
        return None

    def _mask_unsolved_spoiler(
        self, text: str, callback_context: CallbackContext
    ) -> tuple[str, bool]:
        """Prevent accidental explicit leaks of an active, unsolved chapter's answer."""
        case_id = callback_context.state.get("active_case_id")
        if not isinstance(case_id, str) or not case_id:
            return text, False
        record = get_case_store().get_case(case_id)
        if record is None or record.case_status != "active":
            return text, False
        prog = record.progress.get(record.current_chapter)
        if prog is None or prog.solved or prog.revealed:
            return text, False

        expected = re.escape(record.chapters[record.current_chapter].expected_answer)
        leak_re = re.compile(
            rf"\b(?:the\s+(?:final\s+|correct\s+|exact\s+)?answer\s+is|solution\s+is)\s*[:=]?\s*{expected}(?!\w)",
            re.IGNORECASE,
        )
        if leak_re.search(text):
            masked = leak_re.sub("the answer is [hidden so you can crack it!]", text)
            return masked, True
        return text, False

    async def after_model_callback(
        self,
        *,
        callback_context: CallbackContext,
        llm_response: LlmResponse,
    ) -> LlmResponse | None:
        """Self-evaluate outputs for PII, prompt leaks, spoilers, Model Armor, and FKGL."""
        if not llm_response.content or not llm_response.content.parts:
            return None

        tracer = get_tracer()
        with tracer.start_as_current_span("mystery.guardrail.after_model") as span:
            span.set_attribute("mystery.agent_name", callback_context.agent_name)
            modified = False
            new_parts: list[types.Part] = []
            collected_text: list[str] = []

            for part in llm_response.content.parts:
                if not part.text:
                    new_parts.append(part)
                    continue

                text = part.text
                if any(marker in text for marker in _SYSTEM_LEAK_MARKERS):
                    logger.warning(
                        "guardrail_system_prompt_leak_blocked",
                        agent_name=callback_context.agent_name,
                    )
                    return LlmResponse(
                        content=types.Content(
                            role="model",
                            parts=[
                                types.Part.from_text(
                                    text=_friendly_refusal("system_prompt_extraction")
                                )
                            ],
                        )
                    )

                armor = self._screen_with_model_armor(text, is_prompt=False)
                if not armor.allowed:
                    logger.warning(
                        "guardrail_output_blocked",
                        agent_name=callback_context.agent_name,
                        source=armor.source,
                    )
                    return LlmResponse(
                        content=types.Content(
                            role="model",
                            parts=[
                                types.Part.from_text(text=_friendly_refusal("explicit_content"))
                            ],
                        )
                    )

                redaction = self._redactor.redact_text(text, use_cloud_dlp=False)
                if redaction.redacted:
                    text = redaction.text
                    modified = True

                text, spoiler_masked = self._mask_unsolved_spoiler(text, callback_context)
                if spoiler_masked:
                    modified = True
                    span.set_attribute("mystery.guardrail.spoiler_masked", True)
                    logger.warning(
                        "guardrail_spoiler_masked",
                        agent_name=callback_context.agent_name,
                    )

                collected_text.append(text)
                new_parts.append(types.Part.from_text(text=text) if modified else part)

            if collected_text and callback_context.agent_name in _PLAYER_FACING_AGENTS:
                report = analyze_readability(
                    "\n".join(collected_text),
                    min_grade=self._settings.fk_min_grade,
                    max_grade=self._settings.fk_max_grade,
                )
                if report.readability_status != "insufficient_text":
                    span.set_attribute("mystery.readability.fk_grade", report.flesch_kincaid_grade)
                    span.set_attribute("mystery.readability.in_target", report.in_target_range)
                    callback_context.state["last_response_fk_grade"] = report.flesch_kincaid_grade
                    callback_context.state["last_response_fk_status"] = report.readability_status
                    logger.info(
                        "readability_self_eval",
                        agent_name=callback_context.agent_name,
                        fk_grade=report.flesch_kincaid_grade,
                        readability_status=report.readability_status,
                        in_target_range=report.in_target_range,
                        word_count=report.word_count,
                    )

            if not modified:
                return None
            return LlmResponse(
                content=types.Content(
                    role=llm_response.content.role or "model",
                    parts=new_parts,
                )
            )
