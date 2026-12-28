"""Specialized ADK sub-agents and workflow pipelines for Starlight Clue Club.

Demonstrates three composable ADK multi-agent patterns with strategic 3-tier
model routing:
1. ``SequentialAgent`` (``clue_story_pipeline``):
   ``mystery_puzzle_architect`` (REASONING/Pro) -> ``readability_refinement_loop``
   -> ``draft_scene_presenter`` (deterministic ``BaseAgent``).
2. ``LoopAgent`` (``readability_refinement_loop``):
   ``readability_critic_agent`` (LITE/Flash-Lite) <-> ``narrative_polisher_agent``
   (FAST/Flash), exiting early via ``approve_readability_draft`` once the scene
   hits Flesch-Kincaid Grades 6.0-8.5.
3. Specialist delegates:
   - ``math_tutor_agent`` (REASONING/Pro): Socratic misconception coach.
   - ``deduction_strategist`` (REASONING/Pro): strict ``output_schema``
     (``DeductionBriefOutput``) JSON analyst.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator

from google.adk.agents import BaseAgent, LlmAgent, LoopAgent, SequentialAgent
from google.adk.agents.invocation_context import InvocationContext
from google.adk.events.event import Event
from google.adk.models.google_llm import Gemini
from google.genai import types

from math_mystery_agent.config import AgentSettings
from math_mystery_agent.model_routing import TaskProfile, resolve_model_for_task
from math_mystery_agent.plugins.guardrails import build_youth_safety_settings
from math_mystery_agent.prompts import (
    DEDUCTION_STRATEGIST_INSTRUCTION,
    MATH_TUTOR_INSTRUCTION,
    NARRATIVE_POLISHER_INSTRUCTION,
    PUZZLE_ARCHITECT_INSTRUCTION,
    READABILITY_CRITIC_INSTRUCTION,
)
from math_mystery_agent.schemas import DeductionBriefOutput
from math_mystery_agent.tools import (
    approve_readability_draft,
    evaluate_flesch_kincaid_readability,
    evaluate_safe_math_expression,
    generate_chapter_math_clue,
    recall_learner_mastery_memories,
    request_scaffolded_math_hint,
    search_mystery_lore_and_math_guide,
)


def build_gemini_model(model_name: str) -> Gemini:
    """Construct an ADK ``Gemini`` client with bounded retries for transient errors."""
    return Gemini(
        model=model_name,
        retry_options=types.HttpRetryOptions(
            attempts=3,
            initial_delay=1.0,
            max_delay=8.0,
            http_status_codes=[429, 500, 502, 503, 504],
        ),
    )


def build_generation_config(
    temperature: float, *, max_output_tokens: int = 1536
) -> types.GenerateContentConfig:
    """Build a youth-safe ``GenerateContentConfig`` for an ADK ``LlmAgent``."""
    return types.GenerateContentConfig(
        temperature=temperature,
        max_output_tokens=max_output_tokens,
        safety_settings=build_youth_safety_settings(),
    )


class DraftScenePresenterAgent(BaseAgent):
    """Deterministic final step emitting the approved ``draft_scene`` verbatim.

    Avoids an extra LLM call and guarantees that no numbers, equations, or
    coordinates are altered after the readability loop finishes.
    """

    async def _run_async_impl(
        self,
        ctx: InvocationContext,
    ) -> AsyncGenerator[Event, None]:
        draft = str(ctx.session.state.get("draft_scene") or "").strip()
        if not draft:
            draft = (
                "I could not load the chapter scene yet. Please start a new mystery "
                "case first so we can unlock Chapter 1 in the Piano Recital Hall!"
            )
        yield Event(
            author=self.name,
            invocation_id=ctx.invocation_id,
            content=types.Content(
                role="model",
                parts=[types.Part.from_text(text=draft)],
            ),
        )


def build_clue_story_pipeline(settings: AgentSettings) -> SequentialAgent:
    """Build the ``SequentialAgent`` + ``LoopAgent`` clue generation pipeline."""
    architect_route = resolve_model_for_task(TaskProfile.MYSTERY_PLANNING, settings=settings)
    critic_route = resolve_model_for_task(TaskProfile.READABILITY_CRITIQUE, settings=settings)
    polisher_route = resolve_model_for_task(TaskProfile.NARRATIVE_POLISHING, settings=settings)

    mystery_puzzle_architect = LlmAgent(
        name="mystery_puzzle_architect",
        model=build_gemini_model(architect_route.model_name),
        description=(
            "Loads the current or requested chapter's verified math puzzle and drafts "
            "a cozy, hobby-themed mystery scene (reasoning model tier)."
        ),
        instruction=PUZZLE_ARCHITECT_INSTRUCTION,
        tools=[
            generate_chapter_math_clue,
            search_mystery_lore_and_math_guide,
        ],
        output_key="draft_scene",
        generate_content_config=build_generation_config(architect_route.temperature),
    )

    readability_critic_agent = LlmAgent(
        name="readability_critic_agent",
        model=build_gemini_model(critic_route.model_name),
        description=(
            "Evaluates the draft scene's Flesch-Kincaid Grade Level (target 6.0-8.5), "
            "analogy fit, and anti-spoiler rules; approves and exits the loop when ready."
        ),
        instruction=READABILITY_CRITIC_INSTRUCTION,
        include_contents="none",
        tools=[
            evaluate_flesch_kincaid_readability,
            approve_readability_draft,
        ],
        output_key="readability_feedback",
        generate_content_config=build_generation_config(
            critic_route.temperature,
            max_output_tokens=768,
        ),
    )

    narrative_polisher_agent = LlmAgent(
        name="narrative_polisher_agent",
        model=build_gemini_model(polisher_route.model_name),
        description=(
            "Rewrites the draft mystery scene to hit Flesch-Kincaid Grades 6.0-8.5 "
            "while keeping every math number, equation, and coordinate verbatim."
        ),
        instruction=NARRATIVE_POLISHER_INSTRUCTION,
        include_contents="none",
        output_key="draft_scene",
        generate_content_config=build_generation_config(
            polisher_route.temperature,
            max_output_tokens=1024,
        ),
    )

    readability_refinement_loop = LoopAgent(
        name="readability_refinement_loop",
        description=(
            "Iterative self-evaluation loop refining mystery prose until it scores "
            "within Flesch-Kincaid Grades 6.0-8.5 (bounded by max_iterations)."
        ),
        sub_agents=[readability_critic_agent, narrative_polisher_agent],
        max_iterations=settings.readability_max_iterations,
    )

    scene_presenter = DraftScenePresenterAgent(
        name="draft_scene_presenter",
        description="Emits the final approved, readability-checked mystery scene verbatim.",
    )

    return SequentialAgent(
        name="clue_story_pipeline",
        description=(
            "Generates a spoiler-free chapter math clue, weaves in relatable hobby "
            "analogies (piano, K-pop, pop music, swimming, ice skating), and runs a "
            "Flesch-Kincaid Grade 6-8 self-evaluation loop before returning the scene."
        ),
        sub_agents=[
            mystery_puzzle_architect,
            readability_refinement_loop,
            scene_presenter,
        ],
    )


def build_math_tutor_agent(settings: AgentSettings) -> LlmAgent:
    """Build the Socratic math tutor & misconception coach (reasoning tier)."""
    route = resolve_model_for_task(TaskProfile.MISCONCEPTION_TUTORING, settings=settings)
    return LlmAgent(
        name="math_tutor_agent",
        model=build_gemini_model(route.model_name),
        description=(
            "Socratic middle-school math coach (reasoning tier). Transfer here when "
            "the player asks for a hint, wants a concept explained, or misses a clue "
            "repeatedly (recommend_tutor_escalation=True)."
        ),
        instruction=MATH_TUTOR_INSTRUCTION,
        tools=[
            request_scaffolded_math_hint,
            evaluate_safe_math_expression,
            search_mystery_lore_and_math_guide,
            recall_learner_mastery_memories,
            evaluate_flesch_kincaid_readability,
        ],
        generate_content_config=build_generation_config(route.temperature),
    )


def build_deduction_strategist(settings: AgentSettings) -> LlmAgent:
    """Build the structured-output deduction analyst constrained by ``DeductionBriefOutput``."""
    route = resolve_model_for_task(TaskProfile.DEDUCTION_SYNTHESIS, settings=settings)
    return LlmAgent(
        name="deduction_strategist",
        model=build_gemini_model(route.model_name),
        description=(
            "Synthesizes the player's unlocked clues and remaining suspects into a "
            "strictly validated DeductionBriefOutput JSON summary without spoilers."
        ),
        instruction=DEDUCTION_STRATEGIST_INSTRUCTION,
        output_schema=DeductionBriefOutput,
        disallow_transfer_to_parent=True,
        disallow_transfer_to_peers=True,
        generate_content_config=build_generation_config(
            route.temperature,
            max_output_tokens=1024,
        ),
    )
