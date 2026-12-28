"""Strict Pydantic v2 input/output schemas and JSON Schema exports.

Every tool call and structured sub-agent response is validated against a model
configured with ``extra="forbid"`` to constrain LLM arguments, guarantee
predictable output contracts, and emit actionable recovery errors on mismatch.
"""

from __future__ import annotations

from typing import Any, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, ValidationError

MathTopic = Literal[
    "fractions",
    "ratios",
    "percentages",
    "algebra",
    "coordinate_geometry",
]

AnalogyTheme = Literal[
    "piano",
    "kpop",
    "pop_music",
    "swimming",
    "ice_skating",
]

AnswerFormat = Literal[
    "fraction",
    "ratio",
    "number",
    "percentage",
    "coordinate",
]

GradeLevel = Literal[6, 7, 8]

ModelT = TypeVar("ModelT", bound="StrictSchema")


class StrictSchema(BaseModel):
    """Base schema rejecting unknown fields and trimming stray whitespace."""

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
        validate_assignment=True,
    )


# ---------------------------------------------------------------------------
# Shared error & HITL confirmation envelopes
# ---------------------------------------------------------------------------


class ToolErrorResponse(StrictSchema):
    """Guided error payload returned to the LLM instead of raising exceptions."""

    status: Literal["error"] = "error"
    error_code: str = Field(..., min_length=3, max_length=64)
    message: str = Field(..., min_length=5, max_length=600)
    recovery_instruction: str = Field(..., min_length=10, max_length=800)
    suggested_next_tool: str | None = None
    retryable: bool = True


class ConfirmationPendingResponse(StrictSchema):
    """Returned when a high-stakes tool pauses for human-in-the-loop approval."""

    status: Literal["pending_confirmation", "cancelled"]
    action: str = Field(..., min_length=3, max_length=80)
    message: str = Field(..., min_length=5, max_length=600)
    confirmation_prompt: str = Field(..., min_length=5, max_length=600)
    recovery_instruction: str = Field(..., min_length=5, max_length=600)


# ---------------------------------------------------------------------------
# Tool input schemas
# ---------------------------------------------------------------------------


class StartMysteryCaseInput(StrictSchema):
    """Validated input for ``start_new_mystery_case``."""

    grade_level: int = Field(default=7, ge=6, le=8, description="Difficulty grade: 6, 7, or 8.")
    favorite_theme: AnalogyTheme = Field(
        default="kpop",
        description="Preferred hobby theme for extra analogies and hints.",
    )
    detective_nickname: str = Field(
        default="Detective Star",
        min_length=1,
        max_length=40,
        description="Fun, non-PII nickname (never ask for a student's real full name).",
    )
    seed: int | None = Field(
        default=None,
        ge=0,
        le=2_147_483_647,
        description="Optional integer seed for reproducible replay or testing.",
    )


class GenerateChapterClueInput(StrictSchema):
    """Validated input for ``generate_chapter_math_clue``."""

    chapter_number: int | None = Field(
        default=None,
        ge=1,
        le=5,
        description="Chapter 1-5 to load. Omit to load the player's current chapter.",
    )
    analogy_theme_override: AnalogyTheme | None = Field(
        default=None,
        description="Optional hobby theme to spotlight in the bonus analogy.",
    )


class VerifyClueAnswerInput(StrictSchema):
    """Validated input for ``verify_mystery_clue_answer``."""

    student_answer: str = Field(
        ...,
        min_length=1,
        max_length=120,
        description="Raw answer provided by the player (e.g., '3/4', '2:3', '45', 'x = 6', '(3, -2)').",
    )
    chapter_number: int | None = Field(
        default=None,
        ge=1,
        le=5,
        description="Optional chapter 1-5 being answered; defaults to current active chapter.",
    )


class RequestMathHintInput(StrictSchema):
    """Validated input for ``request_scaffolded_math_hint``."""

    chapter_number: int | None = Field(default=None, ge=1, le=5)
    hint_level: int | None = Field(
        default=None,
        ge=1,
        le=3,
        description="1 = gentle nudge, 2 = setup strategy, 3 = almost-there walkthrough. Omit to advance.",
    )
    analogy_theme: AnalogyTheme | None = Field(
        default=None,
        description="Optional hobby theme for the hint analogy.",
    )


class InspectNotebookInput(StrictSchema):
    """Validated input for ``inspect_detective_case_notebook``."""

    include_cleared_suspects: bool = True


class SearchLoreAndGuideInput(StrictSchema):
    """Validated input for ``search_mystery_lore_and_math_guide``."""

    query: str = Field(..., min_length=2, max_length=300)
    topic_filter: MathTopic | None = None
    theme_filter: AnalogyTheme | None = None
    top_k: int = Field(default=3, ge=1, le=8)


class RecordPreferenceInput(StrictSchema):
    """Validated input for ``record_learner_analogy_preference``."""

    favorite_theme: AnalogyTheme
    note: str = Field(
        default="",
        max_length=240,
        description="Short, non-PII learning preference note (automatically scrubbed for PII).",
    )


class RecallMemoriesInput(StrictSchema):
    """Validated input for ``recall_learner_mastery_memories``."""

    query: str = Field(default="math mastery preferences hints", min_length=2, max_length=240)
    top_k: int = Field(default=5, ge=1, le=10)


class EvaluateReadabilityInput(StrictSchema):
    """Validated input for ``evaluate_flesch_kincaid_readability``."""

    text: str = Field(..., min_length=1, max_length=8000)
    min_grade: float = Field(default=6.0, ge=1.0, le=12.0)
    max_grade: float = Field(default=8.5, ge=1.0, le=12.0)


class ApproveReadabilityInput(StrictSchema):
    """Validated input for ``approve_readability_draft``."""

    flesch_kincaid_grade: float = Field(..., ge=0.0, le=20.0)
    summary_reason: str = Field(..., min_length=5, max_length=300)


class SafeMathExpressionInput(StrictSchema):
    """Validated input for ``evaluate_safe_math_expression``."""

    expression: str = Field(
        ...,
        min_length=1,
        max_length=120,
        description="Pure arithmetic expression using numbers, +, -, *, /, //, %, **, and parentheses.",
    )


class RevealSolutionInput(StrictSchema):
    """Validated input for ``reveal_full_clue_solution`` (HITL-gated)."""

    chapter_number: int | None = Field(default=None, ge=1, le=5)
    reason: str = Field(
        default="Player asked to see the full worked solution.",
        min_length=3,
        max_length=240,
    )


class SubmitAccusationInput(StrictSchema):
    """Validated input for ``submit_final_suspect_accusation`` (HITL-gated)."""

    suspect_name: str = Field(..., min_length=2, max_length=60)
    reasoning_summary: str = Field(
        ...,
        min_length=5,
        max_length=500,
        description="Short summary of the clues supporting this accusation.",
    )


class ResetProgressInput(StrictSchema):
    """Validated input for ``reset_mystery_case_progress`` (HITL-gated)."""

    clear_learner_memories: bool = Field(
        default=False,
        description="When True, also deletes saved cross-session learner mastery memories.",
    )
    reason: str = Field(
        default="Player requested a fresh mystery case.",
        min_length=3,
        max_length=240,
    )


# ---------------------------------------------------------------------------
# Tool output schemas
# ---------------------------------------------------------------------------


class SuspectCard(StrictSchema):
    """Public, spoiler-free suspect profile."""

    suspect_id: str
    name: str
    role: str
    hobby_theme: AnalogyTheme
    signature_item: str
    cleared: bool = False


class StartMysteryCaseOutput(StrictSchema):
    """Validated output for ``start_new_mystery_case``."""

    status: Literal["success"] = "success"
    case_id: str
    case_title: str
    detective_nickname: str
    grade_level: int = Field(..., ge=6, le=8)
    favorite_theme: AnalogyTheme
    current_chapter: int = Field(..., ge=1, le=5)
    total_chapters: int = 5
    opening_hook: str
    suspects: list[SuspectCard]
    next_step_instruction: str


class GenerateChapterClueOutput(StrictSchema):
    """Spoiler-free puzzle payload returned by ``generate_chapter_math_clue``."""

    status: Literal["success"] = "success"
    case_id: str
    chapter_number: int = Field(..., ge=1, le=5)
    chapter_title: str
    location: str
    topic: MathTopic
    chapter_theme: AnalogyTheme
    bonus_analogy_theme: AnalogyTheme
    grade_level: int = Field(..., ge=6, le=8)
    scene_setup: str
    math_question: str
    answer_format: AnswerFormat
    answer_format_example: str
    already_solved: bool
    attempts_so_far: int = Field(..., ge=0)
    hints_used: int = Field(..., ge=0)
    remaining_suspect_count: int = Field(..., ge=1, le=5)


class VerifyClueAnswerOutput(StrictSchema):
    """Validated output for ``verify_mystery_clue_answer``."""

    status: Literal["success"] = "success"
    case_id: str
    chapter_number: int = Field(..., ge=1, le=5)
    topic: MathTopic
    is_correct: bool
    already_solved: bool = False
    normalized_submission: str
    feedback: str
    misconception_tag: str | None = None
    points_awarded: int = Field(..., ge=0)
    total_score: int = Field(..., ge=0)
    streak: int = Field(..., ge=0)
    attempts_on_chapter: int = Field(..., ge=0)
    unlocked_clue: str | None = None
    cleared_suspect: str | None = None
    remaining_suspects: list[str]
    next_chapter: int | None = Field(default=None, ge=1, le=5)
    ready_for_accusation: bool = False
    recommend_tutor_escalation: bool = False


class RequestMathHintOutput(StrictSchema):
    """Validated output for ``request_scaffolded_math_hint``."""

    status: Literal["success"] = "success"
    chapter_number: int = Field(..., ge=1, le=5)
    topic: MathTopic
    hint_level: int = Field(..., ge=1, le=3)
    max_hint_level: int = 3
    analogy_theme: AnalogyTheme
    hint_text: str
    analogy_tip: str
    hints_used_on_chapter: int = Field(..., ge=0)
    remaining_potential_points: int = Field(..., ge=0)


class InspectNotebookOutput(StrictSchema):
    """Validated output for ``inspect_detective_case_notebook``."""

    status: Literal["success"] = "success"
    case_id: str
    case_title: str
    case_status: Literal["active", "solved", "closed_unsolved"]
    detective_nickname: str
    grade_level: int = Field(..., ge=6, le=8)
    favorite_theme: AnalogyTheme
    current_chapter: int = Field(..., ge=1, le=5)
    solved_chapters: list[int]
    total_score: int = Field(..., ge=0)
    streak: int = Field(..., ge=0)
    unlocked_clues: list[str]
    remaining_suspects: list[SuspectCard]
    cleared_suspects: list[SuspectCard]
    ready_for_accusation: bool


class LoreEntry(StrictSchema):
    """Single retrieved document from the persistent lore & math guide store."""

    doc_id: str
    title: str
    topic: MathTopic
    theme: AnalogyTheme
    content: str
    similarity_score: float = Field(..., ge=0.0, le=1.0)
    source_backend: Literal["sqlite_vector"]


class SearchLoreAndGuideOutput(StrictSchema):
    """Validated output for ``search_mystery_lore_and_math_guide``."""

    status: Literal["success"] = "success"
    query: str
    results: list[LoreEntry]
    source_backend: Literal["sqlite_vector"]


class RecordPreferenceOutput(StrictSchema):
    """Validated output for ``record_learner_analogy_preference``."""

    status: Literal["success"] = "success"
    favorite_theme: AnalogyTheme
    saved_note: str
    pii_redacted: bool
    message: str


class RecallMemoriesOutput(StrictSchema):
    """Validated output for ``recall_learner_mastery_memories``."""

    status: Literal["success"] = "success"
    query: str
    memories: list[str]
    source_backend: str


class EvaluateReadabilityOutput(StrictSchema):
    """Validated output for ``evaluate_flesch_kincaid_readability``."""

    status: Literal["success"] = "success"
    flesch_kincaid_grade: float
    flesch_reading_ease: float
    word_count: int = Field(..., ge=0)
    sentence_count: int = Field(..., ge=0)
    avg_words_per_sentence: float = Field(..., ge=0.0)
    avg_syllables_per_word: float = Field(..., ge=0.0)
    target_min_grade: float
    target_max_grade: float
    in_target_range: bool
    readability_status: Literal["too_simple", "on_target", "too_complex", "insufficient_text"]
    complex_words: list[str]
    revision_guidance: str


class ApproveReadabilityOutput(StrictSchema):
    """Validated output for ``approve_readability_draft``."""

    status: Literal["approved"] = "approved"
    flesch_kincaid_grade: float
    summary_reason: str
    loop_exited: bool = True


class SafeMathExpressionOutput(StrictSchema):
    """Validated output for ``evaluate_safe_math_expression``."""

    status: Literal["success"] = "success"
    expression: str
    exact_fraction: str
    decimal_value: float


class RevealSolutionOutput(StrictSchema):
    """Validated output for ``reveal_full_clue_solution`` after HITL approval."""

    status: Literal["success"] = "success"
    chapter_number: int = Field(..., ge=1, le=5)
    topic: MathTopic
    expected_answer: str
    solution_steps: list[str]
    unlocked_clue: str
    cleared_suspect: str | None = None
    points_awarded: int = 0
    total_score: int = Field(..., ge=0)
    streak: int = 0
    next_chapter: int | None = Field(default=None, ge=1, le=5)
    ready_for_accusation: bool


class SubmitAccusationOutput(StrictSchema):
    """Validated output for ``submit_final_suspect_accusation`` after HITL approval."""

    status: Literal["success"] = "success"
    case_id: str
    accused_suspect: str
    actual_culprit: str
    verdict_correct: bool
    case_status: Literal["solved", "closed_unsolved"]
    wholesome_resolution: str
    trophy_location: str
    bonus_points: int = Field(..., ge=0)
    final_score: int = Field(..., ge=0)
    detective_badge: str


class ResetProgressOutput(StrictSchema):
    """Validated output for ``reset_mystery_case_progress`` after HITL approval."""

    status: Literal["success"] = "success"
    previous_case_id: str | None = None
    case_cleared: bool
    memories_cleared: int = Field(..., ge=0)
    message: str


# ---------------------------------------------------------------------------
# Structured LLM sub-agent output schemas
# ---------------------------------------------------------------------------


class DeductionBriefOutput(StrictSchema):
    """Strict structured output produced by the ``deduction_strategist`` agent."""

    case_readiness: Literal["keep_investigating", "ready_to_accuse"]
    solved_clue_count: int = Field(..., ge=0, le=5)
    top_remaining_suspects: list[str] = Field(..., min_length=1, max_length=5)
    evidence_highlights: list[str] = Field(..., max_length=6)
    recommended_next_action: str = Field(..., min_length=10, max_length=300)
    encouraging_note: str = Field(..., min_length=10, max_length=240)


# ---------------------------------------------------------------------------
# Helpers & JSON Schema registry
# ---------------------------------------------------------------------------


TOOL_SCHEMA_REGISTRY: dict[str, tuple[type[StrictSchema], type[StrictSchema]]] = {
    "start_new_mystery_case": (StartMysteryCaseInput, StartMysteryCaseOutput),
    "generate_chapter_math_clue": (GenerateChapterClueInput, GenerateChapterClueOutput),
    "verify_mystery_clue_answer": (VerifyClueAnswerInput, VerifyClueAnswerOutput),
    "request_scaffolded_math_hint": (RequestMathHintInput, RequestMathHintOutput),
    "inspect_detective_case_notebook": (InspectNotebookInput, InspectNotebookOutput),
    "search_mystery_lore_and_math_guide": (SearchLoreAndGuideInput, SearchLoreAndGuideOutput),
    "record_learner_analogy_preference": (RecordPreferenceInput, RecordPreferenceOutput),
    "recall_learner_mastery_memories": (RecallMemoriesInput, RecallMemoriesOutput),
    "evaluate_flesch_kincaid_readability": (EvaluateReadabilityInput, EvaluateReadabilityOutput),
    "approve_readability_draft": (ApproveReadabilityInput, ApproveReadabilityOutput),
    "evaluate_safe_math_expression": (SafeMathExpressionInput, SafeMathExpressionOutput),
    "reveal_full_clue_solution": (RevealSolutionInput, RevealSolutionOutput),
    "submit_final_suspect_accusation": (SubmitAccusationInput, SubmitAccusationOutput),
    "reset_mystery_case_progress": (ResetProgressInput, ResetProgressOutput),
}


def make_error(
    *,
    error_code: str,
    message: str,
    recovery_instruction: str,
    suggested_next_tool: str | None = None,
    retryable: bool = True,
) -> dict[str, Any]:
    """Build a schema-validated guided error dictionary for an LLM tool return."""
    return ToolErrorResponse(
        error_code=error_code,
        message=message[:600],
        recovery_instruction=recovery_instruction[:800],
        suggested_next_tool=suggested_next_tool,
        retryable=retryable,
    ).model_dump()


def validate_input(
    schema: type[ModelT],
    payload: dict[str, Any],
    *,
    tool_name: str,
) -> tuple[ModelT | None, dict[str, Any] | None]:
    """Validate raw tool arguments, returning ``(model, None)`` or ``(None, error_dict)``."""
    try:
        return schema.model_validate(payload), None
    except ValidationError as exc:
        details = "; ".join(
            f"{'.'.join(str(p) for p in err['loc']) or 'input'}: {err['msg']}"
            for err in exc.errors()[:4]
        )
        return None, make_error(
            error_code="INVALID_TOOL_ARGUMENTS",
            message=f"Arguments for '{tool_name}' failed schema validation: {details}.",
            recovery_instruction=(
                f"Fix the invalid field(s) ({details}) and call '{tool_name}' again "
                "using only the documented parameter names and allowed value ranges."
            ),
            suggested_next_tool=tool_name,
            retryable=True,
        )


def export_tool_json_schemas() -> dict[str, dict[str, Any]]:
    """Export strict JSON Schema (Draft 2020-12) definitions for all tools."""
    return {
        name: {
            "input_schema": in_cls.model_json_schema(),
            "output_schema": out_cls.model_json_schema(),
            "error_schema": ToolErrorResponse.model_json_schema(),
        }
        for name, (in_cls, out_cls) in TOOL_SCHEMA_REGISTRY.items()
    }
