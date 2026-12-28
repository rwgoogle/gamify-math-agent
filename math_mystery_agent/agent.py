"""Root ADK coordinator agent and production-configured ``App`` entrypoint.

Exposes both ``root_agent`` and ``app`` for automatic discovery by ``adk web``,
``adk run``, ``adk eval``, ``adk deploy agent_engine``, and ``agents-cli``.
"""

from __future__ import annotations

from google.adk.agents import LlmAgent
from google.adk.apps import App
from google.adk.apps.app import ResumabilityConfig
from google.adk.plugins.reflect_retry_tool_plugin import ReflectAndRetryToolPlugin
from google.adk.tools.agent_tool import AgentTool

from math_mystery_agent.config import AgentSettings, get_settings
from math_mystery_agent.memory.compaction import (
    build_context_cache_config,
    build_events_compaction_config,
)
from math_mystery_agent.model_routing import TaskProfile, resolve_model_for_task
from math_mystery_agent.observability.logging_config import configure_logging
from math_mystery_agent.observability.tracing import configure_tracing
from math_mystery_agent.plugins import (
    AsyncMemoryPlugin,
    IntentOutcomeObservabilityPlugin,
    SafetyAndPolicyPlugin,
)
from math_mystery_agent.prompts import COORDINATOR_INSTRUCTION
from math_mystery_agent.sub_agents import (
    build_clue_story_pipeline,
    build_deduction_strategist,
    build_gemini_model,
    build_generation_config,
    build_math_tutor_agent,
)
from math_mystery_agent.tools import (
    evaluate_flesch_kincaid_readability,
    inspect_detective_case_notebook,
    recall_learner_mastery_memories,
    record_learner_analogy_preference,
    reset_mystery_case_progress_tool,
    reveal_full_clue_solution_tool,
    search_mystery_lore_and_math_guide,
    start_new_mystery_case,
    submit_final_suspect_accusation_tool,
    verify_mystery_clue_answer,
)


def build_root_agent(settings: AgentSettings | None = None) -> LlmAgent:
    """Construct the ``starlight_mystery_coordinator`` multi-agent hierarchy."""
    cfg = settings or get_settings()
    coord_route = resolve_model_for_task(TaskProfile.COORDINATOR_ROUTING, settings=cfg)

    clue_story_pipeline = build_clue_story_pipeline(cfg)
    math_tutor_agent = build_math_tutor_agent(cfg)
    deduction_strategist = build_deduction_strategist(cfg)

    return LlmAgent(
        name="starlight_mystery_coordinator",
        model=build_gemini_model(coord_route.model_name),
        description=(
            "Detective Pippa — coordinator for Starlight Clue Club, a stateful "
            "5-chapter middle-school math mystery game (Grades 6-8) featuring "
            "fractions, ratios, percentages, algebra, and coordinate geometry."
        ),
        instruction=COORDINATOR_INSTRUCTION,
        sub_agents=[math_tutor_agent],
        tools=[
            start_new_mystery_case,
            AgentTool(agent=clue_story_pipeline),
            verify_mystery_clue_answer,
            inspect_detective_case_notebook,
            AgentTool(agent=deduction_strategist),
            search_mystery_lore_and_math_guide,
            record_learner_analogy_preference,
            recall_learner_mastery_memories,
            evaluate_flesch_kincaid_readability,
            # High-stakes Human-in-the-Loop (HITL) gated tools:
            reveal_full_clue_solution_tool,
            submit_final_suspect_accusation_tool,
            reset_mystery_case_progress_tool,
        ],
        generate_content_config=build_generation_config(coord_route.temperature),
    )


def build_app(settings: AgentSettings | None = None) -> App:
    """Construct the ADK ``App`` with plugins, compaction, caching, and resumability."""
    cfg = settings or get_settings()
    configure_logging(cfg)
    configure_tracing(cfg)

    coordinator = build_root_agent(cfg)
    return App(
        name=cfg.app_name,
        root_agent=coordinator,
        plugins=[
            # 1. Policy, Model Armor, PII scrubbing, compaction & readability self-eval.
            SafetyAndPolicyPlugin(settings=cfg),
            # 2. Structured JSON intent-vs-outcome logging & OpenTelemetry spans.
            IntentOutcomeObservabilityPlugin(),
            # 3. Built-in ADK self-reflection & retry on unexpected tool exceptions.
            ReflectAndRetryToolPlugin(
                max_retries=2,
                throw_exception_if_retry_exceeded=False,
            ),
            # 4. Non-blocking background memory consolidation after every turn.
            AsyncMemoryPlugin(),
        ],
        events_compaction_config=build_events_compaction_config(cfg),
        context_cache_config=build_context_cache_config(cfg),
        resumability_config=ResumabilityConfig(is_resumable=True),
    )


# Module-level entrypoints discovered by ADK CLI (`adk web`, `adk run`, `adk eval`).
app: App = build_app()
root_agent: LlmAgent = app.root_agent  # type: ignore[assignment]
