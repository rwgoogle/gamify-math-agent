"""Tests for the deterministic math engine, puzzle generator, and readability."""

from __future__ import annotations

import pytest

from math_mystery_agent.game.math_engine import (
    MathParseError,
    check_student_answer,
    evaluate_safe_expression,
)
from math_mystery_agent.game.puzzle_generator import build_mystery_case
from math_mystery_agent.game.story_data import OPENING_HOOK, SUSPECTS
from math_mystery_agent.readability import analyze_readability, count_syllables


@pytest.mark.parametrize("grade", [6, 7, 8])
def test_build_mystery_case_covers_all_topics_and_clears_four_suspects(grade: int) -> None:
    bp = build_mystery_case(grade_level=grade, seed=101)
    assert len(bp.chapters) == 5
    assert [c.topic for c in bp.chapters] == [
        "fractions",
        "ratios",
        "percentages",
        "algebra",
        "coordinate_geometry",
    ]
    assert [c.chapter_theme for c in bp.chapters] == [
        "piano",
        "kpop",
        "pop_music",
        "swimming",
        "ice_skating",
    ]

    cleared = [c.clears_suspect_id for c in bp.chapters[:4]]
    assert len(set(cleared)) == 4
    assert bp.culprit_id not in cleared
    assert set(cleared) | {bp.culprit_id} == {s.suspect_id for s in SUSPECTS}
    assert bp.chapters[4].clears_suspect_id is None

    for ch in bp.chapters:
        res = check_student_answer(
            student_answer=ch.expected_answer,
            expected_answer=ch.expected_answer,
            answer_format=ch.answer_format,
        )
        assert res.is_correct
        fk = analyze_readability(f"{ch.scene_setup} {ch.math_question}")
        assert fk.in_target_range, f"G{grade} Ch{ch.chapter_number} FK={fk.flesch_kincaid_grade}"


def test_seed_reproducibility_and_replay_variety() -> None:
    a = build_mystery_case(grade_level=7, seed=42)
    b = build_mystery_case(grade_level=7, seed=42)
    assert a.culprit_id == b.culprit_id
    assert [c.expected_answer for c in a.chapters] == [c.expected_answer for c in b.chapters]

    culprits = {build_mystery_case(grade_level=7, seed=s).culprit_id for s in range(1, 30)}
    assert len(culprits) >= 4


def test_invalid_grade_raises() -> None:
    with pytest.raises(ValueError, match="grade_level"):
        build_mystery_case(grade_level=5, seed=1)


def test_answer_checker_handles_edge_cases_and_never_leaks() -> None:
    inv = check_student_answer(
        student_answer="4/3",
        expected_answer="3/4",
        answer_format="fraction",
    )
    assert not inv.is_correct
    assert inv.misconception_tag == "inverted_fraction"
    assert "3/4" not in inv.feedback

    with pytest.raises(MathParseError):
        check_student_answer(student_answer="3/0", expected_answer="1/2", answer_format="fraction")
    with pytest.raises(MathParseError):
        check_student_answer(student_answer="hello", expected_answer="2:3", answer_format="ratio")
    with pytest.raises(MathParseError):
        check_student_answer(
            student_answer="only_one",
            expected_answer="(1, 2)",
            answer_format="coordinate",
        )


def test_safe_expression_evaluator() -> None:
    assert evaluate_safe_expression("1/4 + 1/3") == ("7/12", 0.583333)
    assert evaluate_safe_expression("2^3 + (10 - 4) / 2") == ("11", 11.0)
    assert evaluate_safe_expression("-5 + 12") == ("7", 7.0)

    for bad in ("1/0", "2**99", "x + 1", "__import__('os')", "open('/etc/passwd')", ""):
        with pytest.raises(MathParseError):
            evaluate_safe_expression(bad)


def test_readability_calibration_and_syllables() -> None:
    assert count_syllables("piano") == 3
    assert count_syllables("choreography") == 5
    assert count_syllables("ratio") == 3
    assert count_syllables("clue") == 1

    hook = analyze_readability(OPENING_HOOK)
    assert hook.in_target_range
    assert hook.readability_status == "on_target"

    short = analyze_readability("Great job, detective!")
    assert short.readability_status == "insufficient_text"
