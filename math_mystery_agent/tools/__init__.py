"""ADK tool exports for Starlight Clue Club."""

from math_mystery_agent.tools.gameplay_tools import (
    generate_chapter_math_clue,
    inspect_detective_case_notebook,
    request_scaffolded_math_hint,
    start_new_mystery_case,
    verify_mystery_clue_answer,
)
from math_mystery_agent.tools.hitl_tools import (
    HITL_TOOL_NAMES,
    reset_mystery_case_progress,
    reset_mystery_case_progress_tool,
    reveal_full_clue_solution,
    reveal_full_clue_solution_tool,
    submit_final_suspect_accusation,
    submit_final_suspect_accusation_tool,
)
from math_mystery_agent.tools.utility_tools import (
    approve_readability_draft,
    evaluate_flesch_kincaid_readability,
    evaluate_safe_math_expression,
    recall_learner_mastery_memories,
    record_learner_analogy_preference,
    search_mystery_lore_and_math_guide,
)

__all__ = [
    "HITL_TOOL_NAMES",
    "approve_readability_draft",
    "evaluate_flesch_kincaid_readability",
    "evaluate_safe_math_expression",
    "generate_chapter_math_clue",
    "inspect_detective_case_notebook",
    "recall_learner_mastery_memories",
    "record_learner_analogy_preference",
    "request_scaffolded_math_hint",
    "reset_mystery_case_progress",
    "reset_mystery_case_progress_tool",
    "reveal_full_clue_solution",
    "reveal_full_clue_solution_tool",
    "search_mystery_lore_and_math_guide",
    "start_new_mystery_case",
    "submit_final_suspect_accusation",
    "submit_final_suspect_accusation_tool",
    "verify_mystery_clue_answer",
]
