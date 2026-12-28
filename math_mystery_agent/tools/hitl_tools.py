"""Human-in-the-Loop (HITL) gated ADK tools for high-stakes mystery actions.

All three actions are irreversible or materially change the learner's state:
1. ``reveal_full_clue_solution`` — forfeits chapter points and resets streak.
2. ``submit_final_suspect_accusation`` — locks in the final verdict and closes the case.
3. ``reset_mystery_case_progress`` — permanently deletes saved case progress (and
   optionally saved cross-session learner memories).

Each tool enforces **two** layers of explicit human confirmation:
- Wrapped in ``FunctionTool(..., require_confirmation=True)`` for native ADK
  Web UI and ``Runner`` pause/resume via ``adk_request_confirmation``.
- An explicit in-function check of ``tool_context.tool_confirmation`` calling
  ``tool_context.request_confirmation(...)`` so even direct invocations cannot
  execute without an affirmative human ``ToolConfirmation(confirmed=True)``.
"""

from __future__ import annotations

from typing import Any

from google.adk.tools import FunctionTool, ToolContext

from math_mystery_agent.game.story_data import SUSPECTS, SUSPECTS_BY_ID, SuspectProfile
from math_mystery_agent.memory.async_memory import get_memory_consolidator
from math_mystery_agent.memory.case_store import get_case_store
from math_mystery_agent.memory.persistence import SqliteVectorMemoryService, get_memory_service
from math_mystery_agent.observability.logging_config import get_logger
from math_mystery_agent.schemas import (
    ConfirmationPendingResponse,
    ResetProgressInput,
    ResetProgressOutput,
    RevealSolutionInput,
    RevealSolutionOutput,
    SubmitAccusationInput,
    SubmitAccusationOutput,
    make_error,
    validate_input,
)
from math_mystery_agent.tools._helpers import (
    ACCUSATION_BONUS_POINTS,
    apply_clue_unlock,
    compute_detective_badge,
    extract_identity,
    load_active_case,
    sync_case_to_session_state,
)

logger = get_logger("tools.hitl")

HITL_TOOL_NAMES: frozenset[str] = frozenset(
    {
        "reveal_full_clue_solution",
        "submit_final_suspect_accusation",
        "reset_mystery_case_progress",
    }
)


def _check_human_confirmation(
    tool_context: ToolContext,
    *,
    action: str,
    prompt: str,
    payload: dict[str, Any],
) -> dict[str, Any] | None:
    """Pause or cancel execution unless an explicit human approval is attached."""
    confirmation = getattr(tool_context, "tool_confirmation", None)
    if confirmation is None:
        tool_context.request_confirmation(hint=prompt, payload=payload)
        tool_context.actions.skip_summarization = True
        logger.info("hitl_confirmation_requested", action=action, payload=payload)
        return ConfirmationPendingResponse(
            status="pending_confirmation",
            action=action,
            message=f"Execution paused: '{action}' requires explicit human confirmation.",
            confirmation_prompt=prompt,
            recovery_instruction=(
                "Stop and wait for the player (or parent/teacher) to approve or reject "
                "the confirmation request. Do not claim this action has completed."
            ),
        ).model_dump()

    if not bool(confirmation.confirmed):
        logger.info("hitl_confirmation_rejected", action=action)
        return ConfirmationPendingResponse(
            status="cancelled",
            action=action,
            message=f"Action '{action}' was cancelled because confirmation was declined.",
            confirmation_prompt=prompt,
            recovery_instruction=(
                "Acknowledge warmly that nothing was changed and invite the player to "
                "keep investigating or ask for a hint."
            ),
        ).model_dump()

    logger.info("hitl_confirmation_approved", action=action)
    return None


def _match_suspect(raw_name: str) -> SuspectProfile | None:
    needle = raw_name.strip().lower()
    for profile in SUSPECTS:
        if needle in (profile.suspect_id, profile.name.lower(), profile.name.split()[0].lower()):
            return profile
    return None


def reveal_full_clue_solution(
    tool_context: ToolContext,
    chapter_number: int | None = None,
    reason: str = "Player asked to see the full worked solution.",
) -> dict[str, Any]:
    """Reveal a chapter's full worked solution after explicit human confirmation.

    **HIGH-STAKES (HITL-GATED):** Revealing the answer awards 0 points for the
    chapter and resets the player's streak to 0, while unlocking the clue so
    the player is never stuck forever. Always offer ``request_scaffolded_math_hint``
    first; call this only when the player explicitly asks for the full answer.

    Args:
        tool_context: ADK runtime context carrying ``tool_confirmation`` and state.
        chapter_number: Optional chapter number 1-5; defaults to current chapter.
        reason: Short (3-240 character) audit reason describing why the full
            solution is being requested.

    Returns:
        ``ConfirmationPendingResponse`` while awaiting approval or if declined;
        ``RevealSolutionOutput`` (with ``expected_answer``, ``solution_steps``,
        and ``unlocked_clue``) once approved; or ``ToolErrorResponse`` on error.
    """
    parsed, err = validate_input(
        RevealSolutionInput,
        {"chapter_number": chapter_number, "reason": reason},
        tool_name="reveal_full_clue_solution",
    )
    if err or parsed is None:
        return err or make_error(
            error_code="INVALID_TOOL_ARGUMENTS",
            message="Invalid reveal-solution arguments.",
            recovery_instruction="Pass optional chapter_number (1-5) and a brief reason.",
            suggested_next_tool="reveal_full_clue_solution",
        )

    record, case_err = load_active_case(tool_context, require_open=True)
    if case_err or record is None:
        return case_err or make_error(
            error_code="NO_ACTIVE_CASE",
            message="No active case found.",
            recovery_instruction="Call 'start_new_mystery_case' first.",
            suggested_next_tool="start_new_mystery_case",
        )

    target_ch = parsed.chapter_number or record.current_chapter
    puzzle = record.chapters[target_ch]
    gate = _check_human_confirmation(
        tool_context,
        action="reveal_full_clue_solution",
        prompt=(
            f"Confirm revealing the full solution for Chapter {target_ch} "
            f"({puzzle.chapter_title})? This awards 0 points for this chapter "
            "and resets your current streak to 0."
        ),
        payload={"chapter_number": target_ch, "topic": puzzle.topic, "reason": parsed.reason},
    )
    if gate is not None:
        return gate

    prog = record.progress[target_ch]
    prog.solved = True
    prog.revealed = True
    prog.points_awarded = 0
    record.streak = 0
    cleared_name = apply_clue_unlock(record, target_ch)
    get_case_store().save_case(record)
    sync_case_to_session_state(tool_context, record)

    next_ch = record.next_unsolved_chapter()
    return RevealSolutionOutput(
        chapter_number=target_ch,
        topic=puzzle.topic,
        expected_answer=puzzle.expected_answer,
        solution_steps=list(puzzle.solution_steps),
        unlocked_clue=puzzle.clue_reveal,
        cleared_suspect=cleared_name,
        points_awarded=0,
        total_score=record.total_score,
        streak=0,
        next_chapter=next_ch,
        ready_for_accusation=next_ch is None,
    ).model_dump()


def submit_final_suspect_accusation(
    tool_context: ToolContext,
    suspect_name: str,
    reasoning_summary: str,
) -> dict[str, Any]:
    """Lock in the player's final accusation and close the mystery case (HITL).

    **HIGH-STAKES (HITL-GATED):** Permanently closes the active case, reveals
    the wholesome resolution, awards up to +150 bonus points for a correct
    deduction, and grants a final detective badge. Requires explicit human
    confirmation before executing.

    Args:
        tool_context: ADK runtime context carrying ``tool_confirmation`` and state.
        suspect_name: Full or first name of one of the 5 suspects:
            ``"Sora Takahashi"``, ``"Mina Park"``, ``"Zoe Brooks"``,
            ``"Maya Rivera"``, or ``"Chloe Bennett"``.
        reasoning_summary: Short (5-500 character) summary of the clues the
            player used to pick this suspect.

    Returns:
        ``ConfirmationPendingResponse`` while awaiting approval or if declined;
        ``SubmitAccusationOutput`` with the verdict, ``wholesome_resolution``,
        ``final_score``, and ``detective_badge`` once approved; or
        ``ToolErrorResponse`` if the suspect name is unrecognized or no case is open.
    """
    parsed, err = validate_input(
        SubmitAccusationInput,
        {"suspect_name": suspect_name, "reasoning_summary": reasoning_summary},
        tool_name="submit_final_suspect_accusation",
    )
    if err or parsed is None:
        return err or make_error(
            error_code="INVALID_TOOL_ARGUMENTS",
            message="Invalid accusation arguments.",
            recovery_instruction="Provide a valid suspect_name and a 5-500 char reasoning_summary.",
            suggested_next_tool="submit_final_suspect_accusation",
        )

    record, case_err = load_active_case(tool_context, require_open=True)
    if case_err or record is None:
        return case_err or make_error(
            error_code="NO_ACTIVE_CASE",
            message="No open case found to close.",
            recovery_instruction="Call 'start_new_mystery_case' first.",
            suggested_next_tool="start_new_mystery_case",
        )

    accused = _match_suspect(parsed.suspect_name)
    if accused is None:
        valid_names = ", ".join(s.name for s in SUSPECTS)
        return make_error(
            error_code="UNKNOWN_SUSPECT",
            message=f"'{parsed.suspect_name}' is not one of the five showcase suspects.",
            recovery_instruction=(
                f"Ask the player to choose from: {valid_names}, then retry "
                "'submit_final_suspect_accusation'."
            ),
            suggested_next_tool="inspect_detective_case_notebook",
            retryable=True,
        )

    solved_count = len(record.solved_chapters())
    gate = _check_human_confirmation(
        tool_context,
        action="submit_final_suspect_accusation",
        prompt=(
            f"Lock in your final guess that {accused.name} borrowed the Crystal "
            f"Encore Trophy? ({solved_count}/5 clues solved.) This permanently "
            "closes the current case and calculates your final badge."
        ),
        payload={
            "suspect_name": accused.name,
            "solved_clues": solved_count,
            "case_id": record.case_id,
        },
    )
    if gate is not None:
        return gate

    culprit = SUSPECTS_BY_ID[record.culprit_id]
    verdict_correct = accused.suspect_id == culprit.suspect_id
    bonus = ACCUSATION_BONUS_POINTS if verdict_correct else 0
    record.total_score += bonus
    record.accused_suspect_id = accused.suspect_id
    record.case_status = "solved" if verdict_correct else "closed_unsolved"
    get_case_store().save_case(record)
    sync_case_to_session_state(tool_context, record)

    badge = compute_detective_badge(record.total_score, verdict_correct=verdict_correct)
    resolution = f"{culprit.name} {culprit.wholesome_motive}"

    app_name, user_id, _ = extract_identity(tool_context)
    get_memory_consolidator().schedule_note(
        app_name=app_name,
        user_id=user_id,
        text=(
            f"Completed Grade {record.grade_level} mystery ({record.case_status}) "
            f"with {record.total_score} points and badge '{badge}'."
        ),
        metadata={"kind": "case_completed", "badge": badge, "score": record.total_score},
    )

    return SubmitAccusationOutput(
        case_id=record.case_id,
        accused_suspect=accused.name,
        actual_culprit=culprit.name,
        verdict_correct=verdict_correct,
        case_status="solved" if verdict_correct else "closed_unsolved",
        wholesome_resolution=resolution,
        trophy_location=record.trophy_location,
        bonus_points=bonus,
        final_score=record.total_score,
        detective_badge=badge,
    ).model_dump()


async def reset_mystery_case_progress(
    tool_context: ToolContext,
    clear_learner_memories: bool = False,
    reason: str = "Player requested a fresh mystery case.",
) -> dict[str, Any]:
    """Permanently delete the active case (and optionally saved memories) (HITL).

    **HIGH-STAKES (HITL-GATED):** Destructively wipes the current session's
    saved mystery case, score, streak, and unlocked clues from the persistent
    database. When ``clear_learner_memories=True``, also erases cross-session
    learner mastery and preference memories (supporting privacy/deletion
    requests). Requires explicit human confirmation before executing.

    Args:
        tool_context: ADK runtime context carrying ``tool_confirmation`` and state.
        clear_learner_memories: When True, also delete all persisted long-term
            memories for this user. Defaults to False.
        reason: Short (3-240 character) audit reason for the reset.

    Returns:
        ``ConfirmationPendingResponse`` while awaiting approval or if declined;
        ``ResetProgressOutput`` once executed; or ``ToolErrorResponse`` on error.
    """
    parsed, err = validate_input(
        ResetProgressInput,
        {"clear_learner_memories": clear_learner_memories, "reason": reason},
        tool_name="reset_mystery_case_progress",
    )
    if err or parsed is None:
        return err or make_error(
            error_code="INVALID_TOOL_ARGUMENTS",
            message="Invalid reset-progress arguments.",
            recovery_instruction="Pass boolean clear_learner_memories and a short reason.",
            suggested_next_tool="reset_mystery_case_progress",
        )

    scope_text = (
        "your active mystery case AND all saved learner memories"
        if parsed.clear_learner_memories
        else "your active mystery case, score, and unlocked clues"
    )
    gate = _check_human_confirmation(
        tool_context,
        action="reset_mystery_case_progress",
        prompt=f"Permanently delete {scope_text}? This cannot be undone.",
        payload={
            "clear_learner_memories": parsed.clear_learner_memories,
            "reason": parsed.reason,
        },
    )
    if gate is not None:
        return gate

    app_name, user_id, _ = extract_identity(tool_context)
    record, _ = load_active_case(tool_context, require_open=False)
    previous_id: str | None = None
    case_cleared = False
    if record is not None:
        previous_id = record.case_id
        case_cleared = get_case_store().delete_case(record.case_id)

    for key in (
        "active_case_id",
        "case_status",
        "current_chapter",
        "solved_chapters",
        "total_score",
        "streak",
        "remaining_suspects",
        "last_misconception",
        "draft_scene",
        "readability_feedback",
    ):
        tool_context.state[key] = None

    memories_cleared = 0
    if parsed.clear_learner_memories:
        service = get_memory_service()
        if isinstance(service, SqliteVectorMemoryService):
            memories_cleared = await service.clear_user_memories(
                app_name=app_name,
                user_id=user_id,
            )
        else:
            await service.delete_memory(app_name=app_name, user_id=user_id)

    return ResetProgressOutput(
        previous_case_id=previous_id,
        case_cleared=case_cleared,
        memories_cleared=memories_cleared,
        message=(
            "Progress cleared! Call 'start_new_mystery_case' whenever you are "
            "ready for a brand-new Starlight Academy mystery."
        ),
    ).model_dump()


# Pre-wrapped ADK FunctionTools enforcing native HITL confirmation hooks.
reveal_full_clue_solution_tool = FunctionTool(
    reveal_full_clue_solution,
    require_confirmation=True,
)
submit_final_suspect_accusation_tool = FunctionTool(
    submit_final_suspect_accusation,
    require_confirmation=True,
)
reset_mystery_case_progress_tool = FunctionTool(
    reset_mystery_case_progress,
    require_confirmation=True,
)
