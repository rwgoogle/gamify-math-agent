"""Deterministic math mystery engine, story data, and puzzle generator."""

from math_mystery_agent.game.math_engine import (
    AnswerCheckResult,
    MathParseError,
    check_student_answer,
    evaluate_safe_expression,
)
from math_mystery_agent.game.puzzle_generator import (
    ChapterPuzzle,
    MysteryCaseBlueprint,
    build_mystery_case,
)
from math_mystery_agent.game.story_data import (
    CASE_TITLE,
    LORE_AND_MATH_GUIDE_DOCS,
    SUSPECTS,
    SuspectProfile,
)

__all__ = [
    "CASE_TITLE",
    "LORE_AND_MATH_GUIDE_DOCS",
    "SUSPECTS",
    "AnswerCheckResult",
    "ChapterPuzzle",
    "MathParseError",
    "MysteryCaseBlueprint",
    "SuspectProfile",
    "build_mystery_case",
    "check_student_answer",
    "evaluate_safe_expression",
]
