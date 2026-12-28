"""Shared helpers for resolving active mystery cases and syncing session state."""

from __future__ import annotations

from typing import Any

from google.adk.tools import ToolContext

from math_mystery_agent.config import get_settings
from math_mystery_agent.game.story_data import SUSPECTS, SUSPECTS_BY_ID
from math_mystery_agent.memory.case_store import MysteryCaseRecord, get_case_store
from math_mystery_agent.schemas import SuspectCard, make_error

BASE_CHAPTER_POINTS = 100
HINT_PENALTY_POINTS = 15
MIN_CHAPTER_POINTS = 40
STREAK_BONUS_POINTS = 10
ACCUSATION_BONUS_POINTS = 150


def extract_identity(tool_context: ToolContext) -> tuple[str, str, str]:
    """Return ``(app_name, user_id, session_id)`` safely from an ADK ``ToolContext``."""
    cfg = get_settings()
    session = getattr(tool_context, "session", None)
    app_name = str(getattr(session, "app_name", None) or cfg.app_name)
    user_id = str(
        getattr(tool_context, "user_id", None)
        or getattr(session, "user_id", None)
        or "local-detective"
    )
    session_id = str(getattr(session, "id", None) or "local-session")
    return app_name, user_id, session_id


def sync_case_to_session_state(tool_context: ToolContext, record: MysteryCaseRecord) -> None:
    """Mirror strictly spoiler-free case metadata into ADK session state."""
    tool_context.state["active_case_id"] = record.case_id
    tool_context.state["case_status"] = record.case_status
    tool_context.state["grade_level"] = record.grade_level
    tool_context.state["current_chapter"] = record.current_chapter
    tool_context.state["solved_chapters"] = record.solved_chapters()
    tool_context.state["total_score"] = record.total_score
    tool_context.state["streak"] = record.streak
    tool_context.state["user:favorite_theme"] = record.favorite_theme
    tool_context.state["user:detective_nickname"] = record.detective_nickname
    tool_context.state["remaining_suspects"] = [
        s.name for s in SUSPECTS if s.suspect_id not in record.cleared_suspect_ids
    ]


def load_active_case(
    tool_context: ToolContext,
    *,
    require_open: bool = False,
) -> tuple[MysteryCaseRecord | None, dict[str, Any] | None]:
    """Load the persisted case for the current session or return a guided error."""
    store = get_case_store()
    _, _, session_id = extract_identity(tool_context)
    case_id = tool_context.state.get("active_case_id")

    record: MysteryCaseRecord | None = None
    if isinstance(case_id, str) and case_id:
        record = store.get_case(case_id)
    if record is None:
        record = store.get_latest_case_for_session(session_id)

    if record is None:
        return None, make_error(
            error_code="NO_ACTIVE_CASE",
            message="No mystery case has been started for this session yet.",
            recovery_instruction=(
                "Call 'start_new_mystery_case' first (using the player's chosen "
                "grade_level 6-8 and favorite_theme, or defaults grade_level=7 and "
                "favorite_theme='kpop'), then retry this action."
            ),
            suggested_next_tool="start_new_mystery_case",
            retryable=True,
        )

    if require_open and record.case_status != "active":
        return None, make_error(
            error_code="CASE_ALREADY_CLOSED",
            message=f"Case '{record.case_id}' is already closed (status='{record.case_status}').",
            recovery_instruction=(
                "Congratulate the player on finishing and offer to call "
                "'start_new_mystery_case' for a brand-new randomized mystery (or "
                "'inspect_detective_case_notebook' to review the finished case)."
            ),
            suggested_next_tool="start_new_mystery_case",
            retryable=False,
        )

    return record, None


def build_suspect_cards(record: MysteryCaseRecord) -> tuple[list[SuspectCard], list[SuspectCard]]:
    """Return ``(remaining_cards, cleared_cards)`` without revealing the culprit."""
    remaining: list[SuspectCard] = []
    cleared: list[SuspectCard] = []
    cleared_set = set(record.cleared_suspect_ids)
    for profile in SUSPECTS:
        is_cleared = profile.suspect_id in cleared_set
        card = SuspectCard(
            suspect_id=profile.suspect_id,
            name=profile.name,
            role=profile.role,
            hobby_theme=profile.hobby_theme,
            signature_item=profile.signature_item,
            cleared=is_cleared,
        )
        if is_cleared:
            cleared.append(card)
        else:
            remaining.append(card)
    return remaining, cleared


def compute_potential_points(hints_used: int) -> int:
    """Calculate base points still available for a chapter after hint penalties."""
    return max(MIN_CHAPTER_POINTS, BASE_CHAPTER_POINTS - hints_used * HINT_PENALTY_POINTS)


def apply_clue_unlock(record: MysteryCaseRecord, chapter_number: int) -> str | None:
    """Record a chapter's unlocked clue and cleared suspect, returning the cleared name."""
    puzzle = record.chapters[chapter_number]
    if puzzle.clue_reveal not in record.unlocked_clues:
        record.unlocked_clues.append(puzzle.clue_reveal)

    cleared_name: str | None = None
    if puzzle.clears_suspect_id:
        if puzzle.clears_suspect_id not in record.cleared_suspect_ids:
            record.cleared_suspect_ids.append(puzzle.clears_suspect_id)
        profile = SUSPECTS_BY_ID.get(puzzle.clears_suspect_id)
        cleared_name = profile.name if profile else None

    next_ch = record.next_unsolved_chapter()
    if next_ch is not None:
        record.current_chapter = next_ch
    return cleared_name


def compute_detective_badge(score: int, *, verdict_correct: bool) -> str:
    """Award a fun, encouraging detective badge based on final score and verdict."""
    if verdict_correct and score >= 600:
        return "Grand Encore Master Sleuth"
    if verdict_correct and score >= 450:
        return "Starlight Spotlight Detective"
    if verdict_correct:
        return "Crystal Clue Solver"
    return "Rising Backstage Investigator"
