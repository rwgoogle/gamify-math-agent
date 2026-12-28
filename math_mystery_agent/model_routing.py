"""Strategic multi-tier Gemini model routing for cost, latency, and reasoning.

Maps each agent role and dynamic request profile to the most appropriate model:
- ``LITE`` (default ``gemini-3.5-flash-lite``): high-frequency, low-latency tasks
  such as history compaction, readability scoring, and memory summarization.
- ``FAST`` (default ``gemini-3.8-flash``): interactive coordinator routing,
  conversational turns, narrative polishing, and standard clue verification.
- ``REASONING`` (default ``gemini-3.1-pro-preview``): multi-step mystery beat
  planning, Grade 8 / repeated-struggle misconception diagnosis, and structured
  final deduction synthesis.

When ``AI_STUDIO_FREE_TIER=true`` is set for local prototyping on a free-tier
Google AI Studio key (where Pro-tier preview models may be restricted), the
``REASONING`` tier gracefully falls back to ``model_fast`` while preserving
``LITE`` vs. ``FAST`` separation and recording the fallback in the route decision.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from math_mystery_agent.config import AgentSettings, get_settings


class ModelTier(StrEnum):
    """Logical capability tier for model selection."""

    LITE = "lite"
    FAST = "fast"
    REASONING = "reasoning"


class TaskProfile(StrEnum):
    """Distinct workload profiles across the Starlight Clue Club agent graph."""

    HISTORY_COMPACTION = "history_compaction"
    READABILITY_CRITIQUE = "readability_critique"
    MEMORY_CONSOLIDATION = "memory_consolidation"
    COORDINATOR_ROUTING = "coordinator_routing"
    NARRATIVE_POLISHING = "narrative_polishing"
    ANSWER_VERIFICATION = "answer_verification"
    MYSTERY_PLANNING = "mystery_planning"
    MISCONCEPTION_TUTORING = "misconception_tutoring"
    DEDUCTION_SYNTHESIS = "deduction_synthesis"


_DEFAULT_TASK_TIERS: dict[TaskProfile, ModelTier] = {
    TaskProfile.HISTORY_COMPACTION: ModelTier.LITE,
    TaskProfile.READABILITY_CRITIQUE: ModelTier.LITE,
    TaskProfile.MEMORY_CONSOLIDATION: ModelTier.LITE,
    TaskProfile.COORDINATOR_ROUTING: ModelTier.FAST,
    TaskProfile.NARRATIVE_POLISHING: ModelTier.FAST,
    TaskProfile.ANSWER_VERIFICATION: ModelTier.FAST,
    TaskProfile.MYSTERY_PLANNING: ModelTier.REASONING,
    TaskProfile.MISCONCEPTION_TUTORING: ModelTier.REASONING,
    TaskProfile.DEDUCTION_SYNTHESIS: ModelTier.REASONING,
}


@dataclass(frozen=True)
class ModelRouteDecision:
    """Resolved model assignment with an auditable rationale for observability."""

    task_profile: TaskProfile
    requested_tier: ModelTier
    effective_tier: ModelTier
    model_name: str
    temperature: float
    rationale: str
    free_tier_fallback: bool = False


def resolve_model_for_task(
    task_profile: TaskProfile,
    *,
    settings: AgentSettings | None = None,
    grade_level: int = 7,
    failed_attempts: int = 0,
) -> ModelRouteDecision:
    """Select the optimal Gemini model and sampling temperature for a task.

    Args:
        task_profile: Logical workload category being executed.
        settings: Optional ``AgentSettings`` override (defaults to ``get_settings()``).
        grade_level: Active student difficulty level (6, 7, or 8).
        failed_attempts: Consecutive incorrect attempts on the current clue.
            When a student is on a first quick check at Grade 6-7, answer
            verification stays on ``FAST``; repeated misses (2+) escalate to
            ``REASONING`` for deeper misconception analysis.

    Returns:
        A ``ModelRouteDecision`` describing the chosen model ID and rationale.
    """
    cfg = settings or get_settings()
    requested_tier = _DEFAULT_TASK_TIERS[task_profile]
    rationale = f"Default tier '{requested_tier.value}' for task '{task_profile.value}'."

    if task_profile == TaskProfile.ANSWER_VERIFICATION and (
        failed_attempts >= 2 or (grade_level >= 8 and failed_attempts >= 1)
    ):
        requested_tier = ModelTier.REASONING
        rationale = (
            f"Escalated '{task_profile.value}' to reasoning tier "
            f"(grade={grade_level}, failed_attempts={failed_attempts})."
        )

    effective_tier = requested_tier
    free_tier_fallback = False
    if requested_tier == ModelTier.REASONING and cfg.ai_studio_free_tier:
        effective_tier = ModelTier.FAST
        free_tier_fallback = True
        rationale += " Applied AI_STUDIO_FREE_TIER fallback from Pro to Flash."

    model_map = {
        ModelTier.LITE: cfg.model_lite,
        ModelTier.FAST: cfg.model_fast,
        ModelTier.REASONING: cfg.model_reasoning,
    }
    temperature_map = {
        TaskProfile.HISTORY_COMPACTION: 0.1,
        TaskProfile.READABILITY_CRITIQUE: 0.1,
        TaskProfile.MEMORY_CONSOLIDATION: 0.1,
        TaskProfile.COORDINATOR_ROUTING: 0.4,
        TaskProfile.NARRATIVE_POLISHING: 0.5,
        TaskProfile.ANSWER_VERIFICATION: 0.2,
        TaskProfile.MYSTERY_PLANNING: 0.6,
        TaskProfile.MISCONCEPTION_TUTORING: 0.3,
        TaskProfile.DEDUCTION_SYNTHESIS: 0.2,
    }

    return ModelRouteDecision(
        task_profile=task_profile,
        requested_tier=requested_tier,
        effective_tier=effective_tier,
        model_name=model_map[effective_tier],
        temperature=temperature_map[task_profile],
        rationale=rationale,
        free_tier_fallback=free_tier_fallback,
    )


def describe_routing_table(settings: AgentSettings | None = None) -> list[dict[str, object]]:
    """Return a serializable summary of the active model routing table."""
    cfg = settings or get_settings()
    rows: list[dict[str, object]] = []
    for profile in TaskProfile:
        decision = resolve_model_for_task(profile, settings=cfg)
        rows.append(
            {
                "task_profile": decision.task_profile.value,
                "requested_tier": decision.requested_tier.value,
                "effective_tier": decision.effective_tier.value,
                "model_name": decision.model_name,
                "temperature": decision.temperature,
                "free_tier_fallback": decision.free_tier_fallback,
            }
        )
    return rows
