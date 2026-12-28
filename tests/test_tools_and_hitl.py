"""Tests for all 14 ADK tools, strict JSON schemas, guided errors, and HITL gates."""

from __future__ import annotations

import inspect
from typing import Any, cast

from google.adk.tools import ToolContext
from google.adk.tools.tool_confirmation import ToolConfirmation
from jsonschema import Draft202012Validator, validate

from math_mystery_agent.game.story_data import SUSPECTS_BY_ID
from math_mystery_agent.memory.async_memory import get_memory_consolidator
from math_mystery_agent.memory.case_store import get_case_store
from math_mystery_agent.schemas import TOOL_SCHEMA_REGISTRY, export_tool_json_schemas
from math_mystery_agent.tools import (
    approve_readability_draft,
    evaluate_flesch_kincaid_readability,
    evaluate_safe_math_expression,
    generate_chapter_math_clue,
    inspect_detective_case_notebook,
    recall_learner_mastery_memories,
    record_learner_analogy_preference,
    request_scaffolded_math_hint,
    reset_mystery_case_progress,
    reveal_full_clue_solution,
    search_mystery_lore_and_math_guide,
    start_new_mystery_case,
    submit_final_suspect_accusation,
    submit_final_suspect_accusation_tool,
    verify_mystery_clue_answer,
)
from tests.conftest import FakeToolContext


def _ctx(fake: FakeToolContext) -> ToolContext:
    return cast(ToolContext, fake)


def test_all_tools_have_comprehensive_docstrings_and_strict_schemas() -> None:
    funcs: list[Any] = [
        start_new_mystery_case,
        generate_chapter_math_clue,
        verify_mystery_clue_answer,
        request_scaffolded_math_hint,
        inspect_detective_case_notebook,
        search_mystery_lore_and_math_guide,
        record_learner_analogy_preference,
        recall_learner_mastery_memories,
        evaluate_flesch_kincaid_readability,
        approve_readability_draft,
        evaluate_safe_math_expression,
        reveal_full_clue_solution,
        submit_final_suspect_accusation,
        reset_mystery_case_progress,
    ]
    assert {f.__name__ for f in funcs} == set(TOOL_SCHEMA_REGISTRY.keys())

    schemas = export_tool_json_schemas()
    for fn in funcs:
        doc = inspect.getdoc(fn) or ""
        assert len(doc) > 200, f"Docstring too short on {fn.__name__}"
        assert "Args:" in doc and "Returns:" in doc, f"Missing Args/Returns on {fn.__name__}"
        for param in inspect.signature(fn).parameters:
            assert param in doc, f"Param '{param}' missing from {fn.__name__} docstring"

        bundle = schemas[fn.__name__]
        Draft202012Validator.check_schema(bundle["input_schema"])
        Draft202012Validator.check_schema(bundle["output_schema"])
        assert bundle["input_schema"]["additionalProperties"] is False
        assert bundle["output_schema"]["additionalProperties"] is False


async def test_full_five_chapter_playthrough_and_hitl_accusation() -> None:
    fake = FakeToolContext()
    ctx = _ctx(fake)
    schemas = export_tool_json_schemas()

    # Guided error before any case exists
    no_case = generate_chapter_math_clue(ctx)
    assert no_case["status"] == "error"
    assert no_case["error_code"] == "NO_ACTIVE_CASE"
    assert no_case["suggested_next_tool"] == "start_new_mystery_case"

    # Start case (with PII in nickname automatically sanitized)
    started = start_new_mystery_case(
        ctx,
        grade_level=7,
        favorite_theme="ice_skating",
        detective_nickname="kid@example.com",
        seed=42,
    )
    validate(started, schemas["start_new_mystery_case"]["output_schema"])
    assert started["detective_nickname"] == "Detective Star"
    assert len(started["suspects"]) == 5

    # Locked chapter produces guided error
    locked = generate_chapter_math_clue(ctx, chapter_number=3)
    assert locked["status"] == "error"
    assert locked["error_code"] == "CHAPTER_LOCKED"

    # Unparseable answer produces guided error without incrementing attempts
    bad_fmt = verify_mystery_clue_answer(ctx, student_answer="maybe purple?")
    assert bad_fmt["status"] == "error"
    assert bad_fmt["error_code"] == "UNPARSEABLE_MATH_ANSWER"

    # Two wrong answers trigger tutor escalation on Grade 7
    w1 = verify_mystery_clue_answer(ctx, student_answer="99/100")
    assert w1["is_correct"] is False
    assert w1["recommend_tutor_escalation"] is False
    w2 = verify_mystery_clue_answer(ctx, student_answer="98/100")
    assert w2["is_correct"] is False
    assert w2["recommend_tutor_escalation"] is True

    # Request a scaffolded hint using saved ice_skating theme
    hint = request_scaffolded_math_hint(ctx)
    validate(hint, schemas["request_scaffolded_math_hint"]["output_schema"])
    assert hint["hint_level"] == 1
    assert hint["analogy_theme"] == "ice_skating"
    assert hint["remaining_potential_points"] == 85

    # Solve all 5 chapters using server-side stored answers (never leaked in clue output!)
    record = get_case_store().get_case(started["case_id"])
    assert record is not None
    for ch_num in range(1, 6):
        clue = generate_chapter_math_clue(ctx, chapter_number=ch_num)
        validate(clue, schemas["generate_chapter_math_clue"]["output_schema"])
        assert "expected_answer" not in clue
        assert "culprit_id" not in clue
        expected = record.chapters[ch_num].expected_answer
        ver = verify_mystery_clue_answer(ctx, student_answer=expected, chapter_number=ch_num)
        validate(ver, schemas["verify_mystery_clue_answer"]["output_schema"])
        assert ver["is_correct"] is True
        assert ver["unlocked_clue"] is not None

    notebook = inspect_detective_case_notebook(ctx)
    validate(notebook, schemas["inspect_detective_case_notebook"]["output_schema"])
    assert notebook["ready_for_accusation"] is True
    assert len(notebook["remaining_suspects"]) == 1
    assert len(notebook["cleared_suspects"]) == 4

    culprit_name = SUSPECTS_BY_ID[record.culprit_id].name
    assert notebook["remaining_suspects"][0]["name"] == culprit_name

    # Unknown suspect returns guided error
    unknown = submit_final_suspect_accusation(
        ctx,
        suspect_name="Professor Plum",
        reasoning_summary="Not in the showcase.",
    )
    assert unknown["status"] == "error"
    assert unknown["error_code"] == "UNKNOWN_SUSPECT"

    # HITL 1: Unconfirmed direct call pauses and requests confirmation
    pending = submit_final_suspect_accusation(
        ctx,
        suspect_name=culprit_name,
        reasoning_summary="All four other suspects were cleared and the item matched.",
    )
    assert pending["status"] == "pending_confirmation"
    assert len(fake.confirmation_requests) == 1
    assert get_case_store().get_case(started["case_id"]).case_status == "active"  # type: ignore[union-attr]

    # HITL 2: Native ADK FunctionTool wrapper also blocks without confirmation
    ft_blocked = await submit_final_suspect_accusation_tool.run_async(
        args={
            "suspect_name": culprit_name,
            "reasoning_summary": "All clues point here.",
        },
        tool_context=ctx,
    )
    assert "requires confirmation" in ft_blocked["error"].lower()

    # HITL 3: Declined confirmation cancels without closing the case
    fake.tool_confirmation = ToolConfirmation(confirmed=False)
    cancelled = submit_final_suspect_accusation(
        ctx,
        suspect_name=culprit_name,
        reasoning_summary="All clues point here.",
    )
    assert cancelled["status"] == "cancelled"
    assert get_case_store().get_case(started["case_id"]).case_status == "active"  # type: ignore[union-attr]

    # HITL 4: Approved confirmation via FunctionTool closes the case and awards badge
    fake.tool_confirmation = ToolConfirmation(confirmed=True)
    verdict = await submit_final_suspect_accusation_tool.run_async(
        args={
            "suspect_name": culprit_name,
            "reasoning_summary": "All four other suspects were cleared and the item matched.",
        },
        tool_context=ctx,
    )
    validate(verdict, schemas["submit_final_suspect_accusation"]["output_schema"])
    assert verdict["verdict_correct"] is True
    assert verdict["case_status"] == "solved"
    assert verdict["detective_badge"] == "Grand Encore Master Sleuth"

    await get_memory_consolidator().drain()


async def test_reveal_solution_and_reset_progress_hitl_gates() -> None:
    fake = FakeToolContext()
    ctx = _ctx(fake)
    started = start_new_mystery_case(ctx, grade_level=6, favorite_theme="piano", seed=7)
    record_learner_analogy_preference(
        ctx,
        favorite_theme="swimming",
        note="Loves freestyle relays; email is test.kid@example.com",
    )
    await get_memory_consolidator().drain()

    recalled = await recall_learner_mastery_memories(ctx, query="swimming freestyle")
    assert recalled["status"] == "success"
    assert any("swimming" in m for m in recalled["memories"])
    assert all("test.kid@example.com" not in m for m in recalled["memories"])

    # Reveal requires confirmation
    assert reveal_full_clue_solution(ctx)["status"] == "pending_confirmation"
    fake.tool_confirmation = ToolConfirmation(confirmed=True)
    revealed = reveal_full_clue_solution(ctx)
    assert revealed["status"] == "success"
    assert revealed["points_awarded"] == 0
    assert revealed["next_chapter"] == 2

    # Reset requires confirmation
    fake.tool_confirmation = None
    assert (await reset_mystery_case_progress(ctx, clear_learner_memories=True))[
        "status"
    ] == "pending_confirmation"

    fake.tool_confirmation = ToolConfirmation(confirmed=True)
    cleared = await reset_mystery_case_progress(ctx, clear_learner_memories=True)
    assert cleared["status"] == "success"
    assert cleared["case_cleared"] is True
    assert cleared["memories_cleared"] >= 1
    assert get_case_store().get_case(started["case_id"]) is None


def test_readability_approval_and_lore_search_tools() -> None:
    fake = FakeToolContext()
    ctx = _ctx(fake)

    bad_range = evaluate_flesch_kincaid_readability("Some text", min_grade=9.0, max_grade=6.0)
    assert bad_range["error_code"] == "INVALID_GRADE_RANGE"

    rejected = approve_readability_draft(ctx, flesch_kincaid_grade=11.4, summary_reason="Too hard")
    assert rejected["status"] == "error"
    assert rejected["error_code"] == "READABILITY_OUT_OF_RANGE"
    assert not fake.actions.escalate

    approved = approve_readability_draft(
        ctx,
        flesch_kincaid_grade=7.2,
        summary_reason="Clean Grade 7 tone with K-pop analogy.",
    )
    assert approved["status"] == "approved"
    assert fake.actions.escalate is True

    lore = search_mystery_lore_and_math_guide("reflect across y-axis midpoint rink", top_k=2)
    assert lore["status"] == "success"
    assert lore["results"][0]["topic"] == "coordinate_geometry"
