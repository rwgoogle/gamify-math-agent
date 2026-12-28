"""Core gameplay ADK tools for starting cases, serving clues, grading, and hints.

Every tool:
- Uses a specific, descriptive verb-noun name.
- Validates arguments and outputs against strict Pydantic v2 schemas (``extra="forbid"``).
- Keeps ``expected_answer`` and ``culprit_id`` strictly server-side in SQLite.
- Returns structured ``ToolErrorResponse`` payloads with actionable recovery
  instructions instead of crashing on bad input or unexpected runtime errors.
"""

from __future__ import annotations

from typing import Any

from google.adk.tools import ToolContext

from math_mystery_agent.game.math_engine import MathParseError, check_student_answer
from math_mystery_agent.game.puzzle_generator import build_mystery_case
from math_mystery_agent.game.story_data import ANALOGY_TIPS, OPENING_HOOK
from math_mystery_agent.memory.async_memory import get_memory_consolidator
from math_mystery_agent.memory.case_store import MysteryCaseRecord, get_case_store
from math_mystery_agent.model_routing import ModelTier, TaskProfile, resolve_model_for_task
from math_mystery_agent.observability.pii_redaction import get_pii_redactor
from math_mystery_agent.schemas import (
    GenerateChapterClueInput,
    GenerateChapterClueOutput,
    InspectNotebookInput,
    InspectNotebookOutput,
    RequestMathHintInput,
    RequestMathHintOutput,
    StartMysteryCaseInput,
    StartMysteryCaseOutput,
    VerifyClueAnswerInput,
    VerifyClueAnswerOutput,
    make_error,
    validate_input,
)
from math_mystery_agent.tools._helpers import (
    STREAK_BONUS_POINTS,
    apply_clue_unlock,
    build_suspect_cards,
    compute_potential_points,
    extract_identity,
    load_active_case,
    sync_case_to_session_state,
)


def start_new_mystery_case(
    tool_context: ToolContext,
    grade_level: int = 7,
    favorite_theme: str = "kpop",
    detective_nickname: str = "Detective Star",
    seed: int | None = None,
) -> dict[str, Any]:
    """Create and persist a brand-new, randomized 5-chapter math mystery case.

    Call this when a player begins playing for the first time, has no active
    case, or finishes a previous case and wants a fresh replay. Generates five
    linked chapters (fractions, ratios, percentages, algebra, and coordinate
    geometry) with a randomly selected culprit and stores secret answers safely
    in the persistent database.

    Args:
        tool_context: ADK runtime context supplying session state and identity.
        grade_level: Middle-school difficulty level. Must be 6, 7, or 8
            (default: 7).
        favorite_theme: Player's preferred hobby theme for bonus analogies and
            hints. Must be one of ``"piano"``, ``"kpop"``, ``"pop_music"``,
            ``"swimming"``, or ``"ice_skating"`` (default: ``"kpop"``).
        detective_nickname: Fun, fictional, non-PII nickname (1-40 characters,
            default: ``"Detective Star"``). Automatically scrubbed for PII.
        seed: Optional non-negative integer seed (0 to 2147483647) for
            reproducible puzzles during replay or evaluation. Omit for a fresh
            random case.

    Returns:
        A validated ``StartMysteryCaseOutput`` dictionary containing
        ``case_id``, ``opening_hook``, the 5 spoiler-free ``suspects``, and
        ``next_step_instruction``; or a ``ToolErrorResponse`` dictionary with
        ``status="error"`` and ``recovery_instruction`` if validation fails.
    """
    parsed, err = validate_input(
        StartMysteryCaseInput,
        {
            "grade_level": grade_level,
            "favorite_theme": favorite_theme,
            "detective_nickname": detective_nickname,
            "seed": seed,
        },
        tool_name="start_new_mystery_case",
    )
    if err or parsed is None:
        return err or make_error(
            error_code="INVALID_TOOL_ARGUMENTS",
            message="Could not validate case startup arguments.",
            recovery_instruction="Provide grade_level in {6, 7, 8} and a valid favorite_theme.",
            suggested_next_tool="start_new_mystery_case",
        )

    try:
        app_name, user_id, session_id = extract_identity(tool_context)
        clean_nickname = (
            get_pii_redactor()
            .redact_text(
                parsed.detective_nickname,
                use_cloud_dlp=False,
            )
            .text
        )
        if "[REDACTED" in clean_nickname:
            clean_nickname = "Detective Star"

        blueprint = build_mystery_case(grade_level=parsed.grade_level, seed=parsed.seed)
        record = MysteryCaseRecord.from_blueprint(
            blueprint,
            user_id=user_id,
            session_id=session_id,
            detective_nickname=clean_nickname,
            favorite_theme=parsed.favorite_theme,
        )
        get_case_store().save_case(record)
        sync_case_to_session_state(tool_context, record)
        tool_context.state["last_misconception"] = None
        tool_context.state["draft_scene"] = ""
        tool_context.state["readability_feedback"] = ""

        get_memory_consolidator().schedule_note(
            app_name=app_name,
            user_id=user_id,
            text=(
                f"Started a Grade {record.grade_level} mystery case with preferred "
                f"analogy theme '{record.favorite_theme}'."
            ),
            metadata={"kind": "case_started", "grade_level": record.grade_level},
        )

        remaining, _ = build_suspect_cards(record)
        return StartMysteryCaseOutput(
            case_id=record.case_id,
            case_title=record.case_title,
            detective_nickname=record.detective_nickname,
            grade_level=record.grade_level,
            favorite_theme=record.favorite_theme,
            current_chapter=1,
            opening_hook=OPENING_HOOK,
            suspects=remaining,
            next_step_instruction=(
                "Introduce the mystery briefly and call 'clue_story_pipeline' (or "
                "'generate_chapter_math_clue' for chapter 1) to present the first clue."
            ),
        ).model_dump()
    except Exception as exc:
        return make_error(
            error_code="CASE_CREATION_FAILED",
            message=f"Could not create a new mystery case ({type(exc).__name__}).",
            recovery_instruction=(
                "Retry 'start_new_mystery_case' once with default values "
                "(grade_level=7, favorite_theme='kpop'). If it persists, ask the "
                "player to try again shortly."
            ),
            suggested_next_tool="start_new_mystery_case",
            retryable=True,
        )


def generate_chapter_math_clue(
    tool_context: ToolContext,
    chapter_number: int | None = None,
    analogy_theme_override: str | None = None,
) -> dict[str, Any]:
    """Load the spoiler-free math puzzle and scene setup for a mystery chapter.

    Call this to present the current chapter's clue or revisit an unlocked
    chapter. Chapters unlock in order (1 through 5) so the mystery unfolds
    fairly. The expected answer and culprit are intentionally omitted from the
    returned payload to prevent spoilers.

    Args:
        tool_context: ADK runtime context supplying the active case state.
        chapter_number: Optional chapter number from 1 to 5 (1=fractions/piano,
            2=ratios/kpop, 3=percentages/pop_music, 4=algebra/swimming,
            5=coordinate_geometry/ice_skating). Omit to load the player's
            current active chapter.
        analogy_theme_override: Optional hobby theme (``"piano"``, ``"kpop"``,
            ``"pop_music"``, ``"swimming"``, or ``"ice_skating"``) to feature
            as a bonus analogy for this chapter.

    Returns:
        A validated ``GenerateChapterClueOutput`` dictionary with the venue,
        ``scene_setup``, exact ``math_question``, and ``answer_format_example``;
        or a ``ToolErrorResponse`` with ``recovery_instruction`` if no case is
        active or the requested chapter is still locked.
    """
    parsed, err = validate_input(
        GenerateChapterClueInput,
        {
            "chapter_number": chapter_number,
            "analogy_theme_override": analogy_theme_override,
        },
        tool_name="generate_chapter_math_clue",
    )
    if err or parsed is None:
        return err or make_error(
            error_code="INVALID_TOOL_ARGUMENTS",
            message="Invalid chapter request.",
            recovery_instruction="Pass chapter_number between 1 and 5 or omit it.",
            suggested_next_tool="generate_chapter_math_clue",
        )

    record, case_err = load_active_case(tool_context, require_open=False)
    if case_err or record is None:
        return case_err or make_error(
            error_code="NO_ACTIVE_CASE",
            message="No active case found.",
            recovery_instruction="Call 'start_new_mystery_case' first.",
            suggested_next_tool="start_new_mystery_case",
        )

    target_ch = parsed.chapter_number or record.current_chapter
    highest_unlocked = max([1, record.current_chapter, *record.solved_chapters()])
    if target_ch > highest_unlocked:
        return make_error(
            error_code="CHAPTER_LOCKED",
            message=(
                f"Chapter {target_ch} is still locked. The player is currently on "
                f"Chapter {record.current_chapter}."
            ),
            recovery_instruction=(
                f"Call 'generate_chapter_math_clue' with chapter_number={record.current_chapter} "
                "and let the player know they must solve (or confirm revealing) the "
                "current chapter to unlock the next room."
            ),
            suggested_next_tool="generate_chapter_math_clue",
            retryable=True,
        )

    puzzle = record.chapters[target_ch]
    prog = record.progress[target_ch]
    bonus_theme = parsed.analogy_theme_override or record.favorite_theme
    remaining, _ = build_suspect_cards(record)
    sync_case_to_session_state(tool_context, record)

    return GenerateChapterClueOutput(
        case_id=record.case_id,
        chapter_number=puzzle.chapter_number,
        chapter_title=puzzle.chapter_title,
        location=puzzle.location,
        topic=puzzle.topic,
        chapter_theme=puzzle.chapter_theme,
        bonus_analogy_theme=bonus_theme,
        grade_level=puzzle.grade_level,
        scene_setup=puzzle.scene_setup,
        math_question=puzzle.math_question,
        answer_format=puzzle.answer_format,
        answer_format_example=puzzle.answer_format_example,
        already_solved=prog.solved,
        attempts_so_far=prog.attempts,
        hints_used=prog.hints_used,
        remaining_suspect_count=len(remaining),
    ).model_dump()


def verify_mystery_clue_answer(
    tool_context: ToolContext,
    student_answer: str,
    chapter_number: int | None = None,
) -> dict[str, Any]:
    """Deterministically grade a player's math answer and unlock the chapter clue.

    Always call this tool instead of grading math in your head. Uses exact
    rational arithmetic, accepts friendly equivalent notation (such as
    ``"x = 6"``, ``"$45"``, ``"1 1/2"``, or ``"3, -2"``), detects common
    misconceptions without revealing the answer, updates score/streak in the
    persistent database, and schedules an async learner-mastery memory note.

    Args:
        tool_context: ADK runtime context supplying session state and identity.
        student_answer: The player's submitted answer string (1-120 characters),
            for example ``"5/12"``, ``"3:4"``, ``"45"``, ``"x = 6"``, or
            ``"(3, -2)"``. Extract only the math answer from the player's chat
            message before passing it here.
        chapter_number: Optional chapter number 1-5 being answered. Omit to
            grade against the player's current active chapter.

    Returns:
        A validated ``VerifyClueAnswerOutput`` dictionary with ``is_correct``,
        encouraging ``feedback``, ``misconception_tag``, ``points_awarded``,
        ``unlocked_clue`` (only when correct), ``remaining_suspects``, and
        ``recommend_tutor_escalation``; or a ``ToolErrorResponse`` with
        ``recovery_instruction`` when the answer format cannot be parsed.
    """
    parsed, err = validate_input(
        VerifyClueAnswerInput,
        {"student_answer": student_answer, "chapter_number": chapter_number},
        tool_name="verify_mystery_clue_answer",
    )
    if err or parsed is None:
        return err or make_error(
            error_code="INVALID_TOOL_ARGUMENTS",
            message="Missing or invalid student_answer.",
            recovery_instruction="Pass a concise non-empty student_answer string (e.g., '3/4').",
            suggested_next_tool="verify_mystery_clue_answer",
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
    prog = record.progress[target_ch]

    if target_ch > max([1, record.current_chapter, *record.solved_chapters()]):
        return make_error(
            error_code="CHAPTER_LOCKED",
            message=f"Chapter {target_ch} is locked; current chapter is {record.current_chapter}.",
            recovery_instruction=(
                f"Grade the answer against chapter_number={record.current_chapter} or "
                "present the current chapter first with 'generate_chapter_math_clue'."
            ),
            suggested_next_tool="generate_chapter_math_clue",
            retryable=True,
        )

    if prog.solved:
        remaining, _ = build_suspect_cards(record)
        next_ch = record.next_unsolved_chapter()
        return VerifyClueAnswerOutput(
            case_id=record.case_id,
            chapter_number=target_ch,
            topic=puzzle.topic,
            is_correct=True,
            already_solved=True,
            normalized_submission=parsed.student_answer,
            feedback=f"Chapter {target_ch} is already unlocked in your notebook!",
            points_awarded=0,
            total_score=record.total_score,
            streak=record.streak,
            attempts_on_chapter=prog.attempts,
            unlocked_clue=puzzle.clue_reveal,
            remaining_suspects=[s.name for s in remaining],
            next_chapter=next_ch,
            ready_for_accusation=next_ch is None,
            recommend_tutor_escalation=False,
        ).model_dump()

    try:
        check = check_student_answer(
            student_answer=parsed.student_answer,
            expected_answer=puzzle.expected_answer,
            answer_format=puzzle.answer_format,
        )
    except MathParseError as exc:
        return make_error(
            error_code="UNPARSEABLE_MATH_ANSWER",
            message=str(exc),
            recovery_instruction=(
                f"Do not count this as a wrong answer. Ask the player to rewrite their "
                f"answer in '{puzzle.answer_format}' format (example: "
                f"'{puzzle.answer_format_example}'), or extract just the numeric/math "
                "value from their message and retry 'verify_mystery_clue_answer'."
            ),
            suggested_next_tool="verify_mystery_clue_answer",
            retryable=True,
        )

    app_name, user_id, _ = extract_identity(tool_context)
    prog.attempts += 1
    points_awarded = 0
    unlocked_clue: str | None = None
    cleared_name: str | None = None
    escalate_to_tutor = False

    if check.is_correct:
        prog.solved = True
        record.streak += 1
        streak_bonus = STREAK_BONUS_POINTS * max(0, record.streak - 1)
        points_awarded = compute_potential_points(prog.hints_used) + streak_bonus
        prog.points_awarded = points_awarded
        record.total_score += points_awarded
        cleared_name = apply_clue_unlock(record, target_ch)
        unlocked_clue = puzzle.clue_reveal
        tool_context.state["last_misconception"] = None
        memory_text = (
            f"Mastered Grade {record.grade_level} {puzzle.topic} (Chapter {target_ch}) "
            f"in {prog.attempts} attempt(s) using {prog.hints_used} hint(s)."
        )
    else:
        prog.failed_attempts += 1
        prog.last_misconception = check.misconception_tag
        record.streak = 0
        tool_context.state["last_misconception"] = check.misconception_tag
        route = resolve_model_for_task(
            TaskProfile.ANSWER_VERIFICATION,
            grade_level=record.grade_level,
            failed_attempts=prog.failed_attempts,
        )
        escalate_to_tutor = route.requested_tier == ModelTier.REASONING
        memory_text = (
            f"Practicing Grade {record.grade_level} {puzzle.topic}: noticed "
            f"{check.misconception_tag or 'calculation_slip'} on attempt {prog.attempts}."
        )

    get_case_store().save_case(record)
    sync_case_to_session_state(tool_context, record)

    # Persist learner mastery asynchronously without blocking the player's turn.
    get_memory_consolidator().schedule_note(
        app_name=app_name,
        user_id=user_id,
        text=memory_text,
        metadata={
            "kind": "mastery_event",
            "topic": puzzle.topic,
            "grade_level": record.grade_level,
            "is_correct": check.is_correct,
        },
    )

    remaining, _ = build_suspect_cards(record)
    next_ch = record.next_unsolved_chapter()
    return VerifyClueAnswerOutput(
        case_id=record.case_id,
        chapter_number=target_ch,
        topic=puzzle.topic,
        is_correct=check.is_correct,
        normalized_submission=check.normalized_submission,
        feedback=check.feedback,
        misconception_tag=check.misconception_tag,
        points_awarded=points_awarded,
        total_score=record.total_score,
        streak=record.streak,
        attempts_on_chapter=prog.attempts,
        unlocked_clue=unlocked_clue,
        cleared_suspect=cleared_name,
        remaining_suspects=[s.name for s in remaining],
        next_chapter=next_ch,
        ready_for_accusation=next_ch is None,
        recommend_tutor_escalation=escalate_to_tutor,
    ).model_dump()


def request_scaffolded_math_hint(
    tool_context: ToolContext,
    chapter_number: int | None = None,
    hint_level: int | None = None,
    analogy_theme: str | None = None,
) -> dict[str, Any]:
    """Fetch a progressive, spoiler-free hint paired with a hobby analogy.

    Call this when a player asks for a hint or struggles with a clue. Each
    chapter has 3 progressive levels (1 = gentle nudge, 2 = setup strategy,
    3 = almost-there step). Each newly unlocked hint trims 15 points from the
    chapter's maximum reward (never below 40 points).

    Args:
        tool_context: ADK runtime context supplying the active case state.
        chapter_number: Optional chapter number 1-5; defaults to current chapter.
        hint_level: Optional level 1, 2, or 3. Omit to automatically advance to
            the next hint level (capped at 3).
        analogy_theme: Optional hobby theme (``"piano"``, ``"kpop"``,
            ``"pop_music"``, ``"swimming"``, or ``"ice_skating"``). Defaults to
            the player's saved ``favorite_theme``.

    Returns:
        A validated ``RequestMathHintOutput`` dictionary with ``hint_text``,
        ``analogy_tip``, and ``remaining_potential_points``; or a
        ``ToolErrorResponse`` with ``recovery_instruction``.
    """
    parsed, err = validate_input(
        RequestMathHintInput,
        {
            "chapter_number": chapter_number,
            "hint_level": hint_level,
            "analogy_theme": analogy_theme,
        },
        tool_name="request_scaffolded_math_hint",
    )
    if err or parsed is None:
        return err or make_error(
            error_code="INVALID_TOOL_ARGUMENTS",
            message="Invalid hint request parameters.",
            recovery_instruction="Use hint_level 1-3, chapter_number 1-5, and a valid analogy_theme.",
            suggested_next_tool="request_scaffolded_math_hint",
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
    prog = record.progress[target_ch]

    level = parsed.hint_level if parsed.hint_level is not None else min(3, prog.hints_used + 1)
    if level > prog.hints_used and not prog.solved:
        prog.hints_used = level
        get_case_store().save_case(record)
        sync_case_to_session_state(tool_context, record)

    theme = parsed.analogy_theme or record.favorite_theme
    analogy_tip = ANALOGY_TIPS.get(
        (puzzle.topic, theme),
        ANALOGY_TIPS[(puzzle.topic, puzzle.chapter_theme)],
    )

    return RequestMathHintOutput(
        chapter_number=target_ch,
        topic=puzzle.topic,
        hint_level=level,
        analogy_theme=theme,
        hint_text=puzzle.hints[level - 1],
        analogy_tip=analogy_tip,
        hints_used_on_chapter=prog.hints_used,
        remaining_potential_points=compute_potential_points(prog.hints_used),
    ).model_dump()


def inspect_detective_case_notebook(
    tool_context: ToolContext,
    include_cleared_suspects: bool = True,
) -> dict[str, Any]:
    """Read the player's saved score, streak, unlocked clues, and suspect board.

    Call this when the player asks for their progress, score, clues so far, or
    remaining suspects, or before invoking ``deduction_strategist``. Never
    exposes the hidden culprit or unsolved puzzle answers.

    Args:
        tool_context: ADK runtime context supplying the active case state.
        include_cleared_suspects: When True (default), include the list of
            suspects already cleared by alibis; when False, return an empty
            ``cleared_suspects`` list to keep responses compact.

    Returns:
        A validated ``InspectNotebookOutput`` dictionary, or a
        ``ToolErrorResponse`` with ``recovery_instruction`` if no case exists.
    """
    parsed, err = validate_input(
        InspectNotebookInput,
        {"include_cleared_suspects": include_cleared_suspects},
        tool_name="inspect_detective_case_notebook",
    )
    if err or parsed is None:
        return err or make_error(
            error_code="INVALID_TOOL_ARGUMENTS",
            message="Invalid notebook request.",
            recovery_instruction="Pass a boolean for include_cleared_suspects.",
            suggested_next_tool="inspect_detective_case_notebook",
        )

    record, case_err = load_active_case(tool_context, require_open=False)
    if case_err or record is None:
        return case_err or make_error(
            error_code="NO_ACTIVE_CASE",
            message="No active case found.",
            recovery_instruction="Call 'start_new_mystery_case' first.",
            suggested_next_tool="start_new_mystery_case",
        )

    remaining, cleared = build_suspect_cards(record)
    sync_case_to_session_state(tool_context, record)
    return InspectNotebookOutput(
        case_id=record.case_id,
        case_title=record.case_title,
        case_status=record.case_status,
        detective_nickname=record.detective_nickname,
        grade_level=record.grade_level,
        favorite_theme=record.favorite_theme,
        current_chapter=record.current_chapter,
        solved_chapters=record.solved_chapters(),
        total_score=record.total_score,
        streak=record.streak,
        unlocked_clues=list(record.unlocked_clues),
        remaining_suspects=remaining,
        cleared_suspects=cleared if parsed.include_cleared_suspects else [],
        ready_for_accusation=record.next_unsolved_chapter() is None,
    ).model_dump()
