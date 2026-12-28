"""Context-bloat management: ADK event compaction, context caching, and sliding window.

Combines three complementary mechanisms:
1. **ADK ``EventsCompactionConfig`` + ``LlmEventSummarizer``** (using the
   low-cost ``LITE`` Gemini model) with both interval-based and token-threshold
   triggers to summarize older mystery turns in session history.
2. **ADK ``ContextCacheConfig``** for caching the long static constitution and
   tool declarations when ``ENABLE_CONTEXT_CACHING=true`` (recommended on
   Vertex AI / paid Gemini API tiers).
3. **Deterministic sliding-window & token-budget safeguard** applied before
   model calls if an unusually long session still exceeds ``max_context_tokens``,
   preserving function-call/response pairs and compacting older turns into a
   single PII-redacted recap block.
"""

from __future__ import annotations

from dataclasses import dataclass

from google.adk.agents.context_cache_config import ContextCacheConfig
from google.adk.apps.app import EventsCompactionConfig
from google.adk.apps.llm_event_summarizer import LlmEventSummarizer
from google.adk.models.google_llm import Gemini
from google.genai import types

from math_mystery_agent.config import AgentSettings, get_settings
from math_mystery_agent.model_routing import TaskProfile, resolve_model_for_task
from math_mystery_agent.observability.pii_redaction import get_pii_redactor

COMPACTION_PROMPT_TEMPLATE = (
    "Summarize the following earlier turns of a middle-school math mystery game "
    "(Starlight Clue Club) into at most 6 crisp bullet points. Preserve: active "
    "case_id, grade level, favorite hobby theme, solved chapters, unlocked clues, "
    "cleared suspects, current score/streak, and any math misconceptions noticed. "
    "Omit any personal information (emails, phone numbers, real names) and never "
    "invent unsolved answers.\n\n{conversation_history}"
)


@dataclass(frozen=True)
class CompactionStats:
    """Telemetry describing a deterministic sliding-window compaction pass."""

    compacted: bool
    original_turns: int
    retained_turns: int
    estimated_tokens_before: int
    estimated_tokens_after: int
    dropped_turns: int


def build_events_compaction_config(
    settings: AgentSettings | None = None,
) -> EventsCompactionConfig:
    """Create the ADK-native ``EventsCompactionConfig`` backed by the LITE model."""
    cfg = settings or get_settings()
    route = resolve_model_for_task(TaskProfile.HISTORY_COMPACTION, settings=cfg)
    summarizer = LlmEventSummarizer(
        llm=Gemini(model=route.model_name),
        prompt_template=COMPACTION_PROMPT_TEMPLATE,
    )
    return EventsCompactionConfig(
        summarizer=summarizer,
        compaction_interval=cfg.compaction_interval,
        overlap_size=cfg.compaction_overlap_size,
        token_threshold=cfg.max_context_tokens,
        event_retention_size=cfg.sliding_window_keep_turns,
    )


def build_context_cache_config(
    settings: AgentSettings | None = None,
) -> ContextCacheConfig | None:
    """Create an ADK ``ContextCacheConfig`` when context caching is enabled."""
    cfg = settings or get_settings()
    if not cfg.enable_context_caching:
        return None
    return ContextCacheConfig(
        min_tokens=cfg.context_cache_min_tokens,
        ttl_seconds=cfg.context_cache_ttl_seconds,
        cache_intervals=10,
    )


def estimate_content_tokens(content: types.Content) -> int:
    """Estimate token count for a ``types.Content`` (~4 chars per token heuristic)."""
    if not content.parts:
        return 0
    chars = 0
    for part in content.parts:
        if part.text:
            chars += len(part.text)
        elif part.function_call is not None:
            chars += len(str(part.function_call.name or "")) + len(
                str(part.function_call.args or "")
            )
        elif part.function_response is not None:
            chars += len(str(part.function_response.name or "")) + len(
                str(part.function_response.response or "")
            )
    return max(1, (chars + 3) // 4)


def estimate_contents_tokens(contents: list[types.Content]) -> int:
    """Estimate total tokens across a sequence of ``types.Content`` turns."""
    return sum(estimate_content_tokens(item) for item in contents)


def _has_function_response(content: types.Content) -> bool:
    return any(part.function_response is not None for part in (content.parts or []))


def _summarize_dropped_turns(dropped: list[types.Content], *, max_bullets: int = 8) -> str:
    redactor = get_pii_redactor()
    bullets: list[str] = []
    for item in dropped:
        role = item.role or "turn"
        texts = [p.text.strip() for p in (item.parts or []) if p.text and p.text.strip()]
        if not texts:
            continue
        snippet = " ".join(texts)
        if len(snippet) > 140:
            snippet = snippet[:137] + "..."
        clean = redactor.redact_text(snippet, use_cloud_dlp=False).text
        bullets.append(f"- [{role}] {clean}")
        if len(bullets) >= max_bullets:
            break
    header = (
        f"[Compacted earlier mystery history: {len(dropped)} older messages summarized "
        "to stay within the token budget.]"
    )
    if not bullets:
        return header
    return header + "\n" + "\n".join(bullets)


def compact_contents_sliding_window(
    contents: list[types.Content],
    *,
    max_tokens: int,
    keep_recent_turns: int,
) -> tuple[list[types.Content], CompactionStats]:
    """Trim and summarize older turns when ``contents`` exceeds ``max_tokens``.

    Never splits an orphaned ``function_response`` away from its preceding
    ``function_call`` so the Gemini API conversation contract stays valid.
    """
    tokens_before = estimate_contents_tokens(contents)
    total = len(contents)
    if tokens_before <= max_tokens or total <= max(2, keep_recent_turns):
        return contents, CompactionStats(
            compacted=False,
            original_turns=total,
            retained_turns=total,
            estimated_tokens_before=tokens_before,
            estimated_tokens_after=tokens_before,
            dropped_turns=0,
        )

    split_idx = max(1, total - keep_recent_turns)
    # Walk backward if the window starts on a function_response so its call stays attached.
    while split_idx > 1 and _has_function_response(contents[split_idx]):
        split_idx -= 1

    dropped = contents[:split_idx]
    kept = contents[split_idx:]
    recap = types.Content(
        role="user",
        parts=[types.Part.from_text(text=_summarize_dropped_turns(dropped))],
    )
    compacted = [recap, *kept]
    tokens_after = estimate_contents_tokens(compacted)
    return compacted, CompactionStats(
        compacted=True,
        original_turns=total,
        retained_turns=len(compacted),
        estimated_tokens_before=tokens_before,
        estimated_tokens_after=tokens_after,
        dropped_turns=len(dropped),
    )
