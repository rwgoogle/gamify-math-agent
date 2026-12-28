"""Knowledge-retrieval, memory, readability, and safe-calculator ADK tools."""

from __future__ import annotations

from typing import Any

from google.adk.tools import ToolContext

from math_mystery_agent.config import get_settings
from math_mystery_agent.game.math_engine import MathParseError, evaluate_safe_expression
from math_mystery_agent.memory.async_memory import get_memory_consolidator
from math_mystery_agent.memory.case_store import get_case_store
from math_mystery_agent.memory.persistence import get_memory_service
from math_mystery_agent.observability.pii_redaction import get_pii_redactor
from math_mystery_agent.readability import analyze_readability
from math_mystery_agent.schemas import (
    ApproveReadabilityInput,
    ApproveReadabilityOutput,
    EvaluateReadabilityInput,
    EvaluateReadabilityOutput,
    RecallMemoriesInput,
    RecallMemoriesOutput,
    RecordPreferenceInput,
    RecordPreferenceOutput,
    SafeMathExpressionInput,
    SafeMathExpressionOutput,
    SearchLoreAndGuideInput,
    SearchLoreAndGuideOutput,
    make_error,
    validate_input,
)
from math_mystery_agent.tools._helpers import (
    extract_identity,
    load_active_case,
    sync_case_to_session_state,
)


def search_mystery_lore_and_math_guide(
    query: str,
    topic_filter: str | None = None,
    theme_filter: str | None = None,
    top_k: int = 3,
) -> dict[str, Any]:
    """Search the persistent vector-indexed mystery lore and math-strategy guide.

    Call this to ground venue descriptions, backstage timeline facts, or
    middle-school math formulas (fractions, ratios, percentages, linear
    equations, coordinate geometry) in the persistent knowledge store.

    Args:
        query: Natural-language search query (2-300 characters), for example
            ``"reverse percentage discount pop merch"`` or ``"reflect across y-axis"``.
        topic_filter: Optional exact topic filter: ``"fractions"``,
            ``"ratios"``, ``"percentages"``, ``"algebra"``, or
            ``"coordinate_geometry"``.
        theme_filter: Optional exact hobby filter: ``"piano"``, ``"kpop"``,
            ``"pop_music"``, ``"swimming"``, or ``"ice_skating"``.
        top_k: Maximum number of ranked documents to return (1-8, default: 3).

    Returns:
        A validated ``SearchLoreAndGuideOutput`` dictionary containing ranked
        ``LoreEntry`` items with ``similarity_score``, or a
        ``ToolErrorResponse`` with ``recovery_instruction``.
    """
    parsed, err = validate_input(
        SearchLoreAndGuideInput,
        {
            "query": query,
            "topic_filter": topic_filter,
            "theme_filter": theme_filter,
            "top_k": top_k,
        },
        tool_name="search_mystery_lore_and_math_guide",
    )
    if err or parsed is None:
        return err or make_error(
            error_code="INVALID_TOOL_ARGUMENTS",
            message="Invalid lore search query.",
            recovery_instruction="Provide a query of 2-300 characters and optional valid filters.",
            suggested_next_tool="search_mystery_lore_and_math_guide",
        )

    try:
        results = get_case_store().search_lore(
            parsed.query,
            topic_filter=parsed.topic_filter,
            theme_filter=parsed.theme_filter,
            top_k=parsed.top_k,
        )
        return SearchLoreAndGuideOutput(
            query=parsed.query,
            results=results,
            source_backend="sqlite_vector",
        ).model_dump()
    except Exception as exc:
        return make_error(
            error_code="LORE_SEARCH_FAILED",
            message=f"Could not query the lore knowledge store ({type(exc).__name__}).",
            recovery_instruction=(
                "Retry 'search_mystery_lore_and_math_guide' without topic_filter or "
                "theme_filter, or proceed using 'request_scaffolded_math_hint'."
            ),
            suggested_next_tool="request_scaffolded_math_hint",
            retryable=True,
        )


def record_learner_analogy_preference(
    tool_context: ToolContext,
    favorite_theme: str,
    note: str = "",
) -> dict[str, Any]:
    """Save the player's favorite hobby analogy theme (with active PII scrubbing).

    Call this whenever the player expresses a preference for piano, K-pop,
    current pop music, swimming, or ice skating, or shares a helpful learning
    style note (e.g., "I like visual step-by-step hints"). Updates session
    state immediately and writes to persistent memory asynchronously in the
    background after redacting any accidental PII.

    Args:
        tool_context: ADK runtime context supplying session state and identity.
        favorite_theme: One of ``"piano"``, ``"kpop"``, ``"pop_music"``,
            ``"swimming"``, or ``"ice_skating"``.
        note: Optional short, non-PII preference note (max 240 characters).
            Never intentionally store personal details; any detected PII is
            automatically redacted before storage.

    Returns:
        A validated ``RecordPreferenceOutput`` dictionary reporting the saved
        theme, scrubbed note, and ``pii_redacted`` flag; or a
        ``ToolErrorResponse`` with ``recovery_instruction``.
    """
    parsed, err = validate_input(
        RecordPreferenceInput,
        {"favorite_theme": favorite_theme, "note": note},
        tool_name="record_learner_analogy_preference",
    )
    if err or parsed is None:
        return err or make_error(
            error_code="INVALID_TOOL_ARGUMENTS",
            message="Invalid analogy preference.",
            recovery_instruction=(
                "Choose favorite_theme from: 'piano', 'kpop', 'pop_music', "
                "'swimming', or 'ice_skating'."
            ),
            suggested_next_tool="record_learner_analogy_preference",
        )

    app_name, user_id, _ = extract_identity(tool_context)
    redaction = get_pii_redactor().redact_text(parsed.note, use_cloud_dlp=False)
    tool_context.state["user:favorite_theme"] = parsed.favorite_theme

    record, _ = load_active_case(tool_context, require_open=False)
    if record is not None:
        record.favorite_theme = parsed.favorite_theme
        get_case_store().save_case(record)
        sync_case_to_session_state(tool_context, record)

    memory_text = f"Learner prefers '{parsed.favorite_theme}' analogies."
    if redaction.text:
        memory_text += f" Note: {redaction.text}"

    get_memory_consolidator().schedule_note(
        app_name=app_name,
        user_id=user_id,
        text=memory_text,
        metadata={"kind": "preference", "favorite_theme": parsed.favorite_theme},
    )

    msg = f"Saved '{parsed.favorite_theme}' as your favorite analogy theme!"
    if redaction.redacted:
        msg += " (Personal details were automatically redacted for privacy.)"

    return RecordPreferenceOutput(
        favorite_theme=parsed.favorite_theme,
        saved_note=redaction.text,
        pii_redacted=redaction.redacted,
        message=msg,
    ).model_dump()


async def recall_learner_mastery_memories(
    tool_context: ToolContext,
    query: str = "math mastery preferences hints",
    top_k: int = 5,
) -> dict[str, Any]:
    """Retrieve the player's saved, PII-scrubbed preferences and math mastery notes.

    Call this when welcoming a returning player or tailoring a tutoring hint to
    past strengths, favorite hobbies, and recent misconceptions. Queries the
    configured persistent memory backend (``SqliteVectorMemoryService`` locally
    or ``VertexAiMemoryBankService`` on Google Cloud).

    Args:
        tool_context: ADK runtime context supplying ``app_name`` and ``user_id``.
        query: Search query describing what to recall (2-240 characters,
            default: ``"math mastery preferences hints"``).
        top_k: Maximum number of memory snippets to return (1-10, default: 5).

    Returns:
        A validated ``RecallMemoriesOutput`` dictionary with ``memories`` and
        ``source_backend``, or a ``ToolErrorResponse`` on failure.
    """
    parsed, err = validate_input(
        RecallMemoriesInput,
        {"query": query, "top_k": top_k},
        tool_name="recall_learner_mastery_memories",
    )
    if err or parsed is None:
        return err or make_error(
            error_code="INVALID_TOOL_ARGUMENTS",
            message="Invalid memory recall query.",
            recovery_instruction="Provide a query of 2-240 characters and top_k between 1 and 10.",
            suggested_next_tool="recall_learner_mastery_memories",
        )

    app_name, user_id, _ = extract_identity(tool_context)
    cfg = get_settings()
    try:
        response = await get_memory_service().search_memory(
            app_name=app_name,
            user_id=user_id,
            query=parsed.query,
        )
        snippets: list[str] = []
        for entry in response.memories[: parsed.top_k]:
            if entry.content and entry.content.parts:
                text = " ".join(p.text.strip() for p in entry.content.parts if p.text)
                if text:
                    snippets.append(text)
        return RecallMemoriesOutput(
            query=parsed.query,
            memories=snippets,
            source_backend=cfg.memory_backend,
        ).model_dump()
    except Exception as exc:
        return make_error(
            error_code="MEMORY_RECALL_FAILED",
            message=f"Could not retrieve saved learner memories ({type(exc).__name__}).",
            recovery_instruction=(
                "Continue the game smoothly using current session state and "
                "'inspect_detective_case_notebook' without blocking the player."
            ),
            suggested_next_tool="inspect_detective_case_notebook",
            retryable=True,
        )


def evaluate_flesch_kincaid_readability(
    text: str,
    min_grade: float = 6.0,
    max_grade: float = 8.5,
) -> dict[str, Any]:
    """Measure the Flesch-Kincaid Grade Level of a draft message for Grades 6-8.

    Call this to verify that a mystery scene, hint, or explanation lands inside
    the middle-school target band (default 6.0 to 8.5). Returns exact metrics,
    a list of 3+ syllable words, and concrete revision guidance when the draft
    is too simple or too complex.

    Args:
        text: Candidate player-facing prose to score (1-8000 characters).
            Markdown and coordinate pairs are normalized before scoring.
        min_grade: Minimum acceptable Flesch-Kincaid grade (1.0-12.0,
            default: 6.0).
        max_grade: Maximum acceptable Flesch-Kincaid grade (1.0-12.0,
            default: 8.5). Must be greater than or equal to ``min_grade``.

    Returns:
        A validated ``EvaluateReadabilityOutput`` dictionary with
        ``flesch_kincaid_grade``, ``in_target_range``, ``readability_status``,
        and ``revision_guidance``; or a ``ToolErrorResponse`` on invalid bounds.
    """
    parsed, err = validate_input(
        EvaluateReadabilityInput,
        {"text": text, "min_grade": min_grade, "max_grade": max_grade},
        tool_name="evaluate_flesch_kincaid_readability",
    )
    if err or parsed is None:
        return err or make_error(
            error_code="INVALID_TOOL_ARGUMENTS",
            message="Invalid readability evaluation input.",
            recovery_instruction="Pass non-empty text and numeric min_grade/max_grade in [1.0, 12.0].",
            suggested_next_tool="evaluate_flesch_kincaid_readability",
        )

    if parsed.min_grade > parsed.max_grade:
        return make_error(
            error_code="INVALID_GRADE_RANGE",
            message=f"min_grade ({parsed.min_grade}) cannot exceed max_grade ({parsed.max_grade}).",
            recovery_instruction=(
                "Retry 'evaluate_flesch_kincaid_readability' with min_grade=6.0 and max_grade=8.5."
            ),
            suggested_next_tool="evaluate_flesch_kincaid_readability",
            retryable=True,
        )

    report = analyze_readability(
        parsed.text,
        min_grade=parsed.min_grade,
        max_grade=parsed.max_grade,
    )
    return EvaluateReadabilityOutput(
        flesch_kincaid_grade=report.flesch_kincaid_grade,
        flesch_reading_ease=report.flesch_reading_ease,
        word_count=report.word_count,
        sentence_count=report.sentence_count,
        avg_words_per_sentence=report.avg_words_per_sentence,
        avg_syllables_per_word=report.avg_syllables_per_word,
        target_min_grade=report.target_min_grade,
        target_max_grade=report.target_max_grade,
        in_target_range=report.in_target_range,
        readability_status=report.readability_status,
        complex_words=list(report.complex_words),
        revision_guidance=report.revision_guidance,
    ).model_dump()


def approve_readability_draft(
    tool_context: ToolContext,
    flesch_kincaid_grade: float,
    summary_reason: str,
) -> dict[str, Any]:
    """Approve a verified Grade 6-8 draft scene and exit the refinement loop.

    Call this ONLY inside ``readability_critic_agent`` after
    ``evaluate_flesch_kincaid_readability`` confirms ``in_target_range=True``
    and the draft is spoiler-free with a relatable hobby analogy. Rejects
    approval if the reported grade is outside the configured 6-8 band.

    Args:
        tool_context: ADK runtime context used to set ``actions.escalate = True``.
        flesch_kincaid_grade: The exact grade level returned by
            ``evaluate_flesch_kincaid_readability``.
        summary_reason: Brief (5-300 character) explanation confirming why the
            draft passed readability, analogy, and anti-spoiler checks.

    Returns:
        A validated ``ApproveReadabilityOutput`` dictionary with
        ``loop_exited=True``, or a ``ToolErrorResponse`` if the grade falls
        outside the allowed target band.
    """
    parsed, err = validate_input(
        ApproveReadabilityInput,
        {
            "flesch_kincaid_grade": flesch_kincaid_grade,
            "summary_reason": summary_reason,
        },
        tool_name="approve_readability_draft",
    )
    if err or parsed is None:
        return err or make_error(
            error_code="INVALID_TOOL_ARGUMENTS",
            message="Invalid readability approval arguments.",
            recovery_instruction="Pass the measured numeric flesch_kincaid_grade and a brief summary_reason.",
            suggested_next_tool="approve_readability_draft",
        )

    cfg = get_settings()
    if not (cfg.fk_min_grade <= parsed.flesch_kincaid_grade <= cfg.fk_max_grade):
        return make_error(
            error_code="READABILITY_OUT_OF_RANGE",
            message=(
                f"Cannot approve draft at Flesch-Kincaid grade {parsed.flesch_kincaid_grade}; "
                f"target band is {cfg.fk_min_grade}-{cfg.fk_max_grade}."
            ),
            recovery_instruction=(
                "Do NOT call 'approve_readability_draft' yet. Instead, output specific "
                "revision feedback so 'narrative_polisher_agent' can rewrite the draft "
                f"into the {cfg.fk_min_grade}-{cfg.fk_max_grade} band."
            ),
            suggested_next_tool="evaluate_flesch_kincaid_readability",
            retryable=False,
        )

    tool_context.state["readability_approved"] = True
    tool_context.state["last_approved_fk_grade"] = parsed.flesch_kincaid_grade
    tool_context.actions.escalate = True
    return ApproveReadabilityOutput(
        flesch_kincaid_grade=parsed.flesch_kincaid_grade,
        summary_reason=parsed.summary_reason,
        loop_exited=True,
    ).model_dump()


def evaluate_safe_math_expression(expression: str) -> dict[str, Any]:
    """Safely compute an exact arithmetic expression using an AST allowlist.

    Use this to double-check arithmetic for parallel practice examples during
    tutoring (never to reveal the active clue's answer, and never use it to
    grade a student's submission—use ``verify_mystery_clue_answer`` instead).
    Supports numbers, parentheses, ``+``, ``-``, ``*``, ``/``, ``//``, ``%``,
    and integer exponents ``**`` (or ``^``) up to ±12. Never calls ``eval()``.

    Args:
        expression: Pure numeric arithmetic expression (1-120 characters), such
            as ``"1/4 + 1/3"`` or ``"60 * (1 - 0.25)"``. Variables and function
            calls are strictly rejected.

    Returns:
        A validated ``SafeMathExpressionOutput`` with ``exact_fraction`` and
        ``decimal_value``, or a ``ToolErrorResponse`` with
        ``recovery_instruction`` on syntax errors, variables, or division by zero.
    """
    parsed, err = validate_input(
        SafeMathExpressionInput,
        {"expression": expression},
        tool_name="evaluate_safe_math_expression",
    )
    if err or parsed is None:
        return err or make_error(
            error_code="INVALID_TOOL_ARGUMENTS",
            message="Invalid arithmetic expression argument.",
            recovery_instruction="Pass a pure numeric expression string of 1-120 characters.",
            suggested_next_tool="evaluate_safe_math_expression",
        )

    try:
        exact_frac, dec_val = evaluate_safe_expression(parsed.expression)
        return SafeMathExpressionOutput(
            expression=parsed.expression,
            exact_fraction=exact_frac,
            decimal_value=dec_val,
        ).model_dump()
    except MathParseError as exc:
        return make_error(
            error_code="INVALID_MATH_EXPRESSION",
            message=str(exc),
            recovery_instruction=(
                "Rewrite 'expression' using only numbers, parentheses, and +, -, *, /, "
                "//, %, or ** (with non-zero divisors and no variables or function calls), "
                "then retry 'evaluate_safe_math_expression'."
            ),
            suggested_next_tool="evaluate_safe_math_expression",
            retryable=True,
        )
