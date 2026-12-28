"""Exact, deterministic math parsing, answer verification, and safe AST evaluation.

Never uses ``eval()`` or ``exec()``. Uses Python's ``fractions.Fraction`` for
exact rational arithmetic so middle-school answers like ``3/4``, ``0.75``,
``1 1/2``, ``2:3``, ``x = 6``, ``$48``, ``25%``, and ``(3, -2)`` are verified
reliably without floating-point drift or LLM arithmetic hallucinations.
"""

from __future__ import annotations

import ast
import math
import re
from dataclasses import dataclass
from fractions import Fraction

from math_mystery_agent.schemas import AnswerFormat

_MAX_EXPONENT = 12
_MAX_AST_NODES = 40
_VAR_PREFIX_RE = re.compile(r"^[a-zA-Z]\s*=\s*")
_MIXED_FRAC_RE = re.compile(r"^(-?\d+)\s+(\d+)\s*/\s*(\d+)$")
_SIMPLE_FRAC_RE = re.compile(r"^(-?\d+)\s*/\s*(-?\d+)$")
_DECIMAL_NUM_RE = re.compile(r"^-?\d+(?:\.\d+)?$")
_RATIO_RE = re.compile(r"^(-?\d+)\s*(?::|to)\s*(-?\d+)$", re.IGNORECASE)
_COORD_RE = re.compile(r"^\(?\s*([^,]+?)\s*,\s*([^,]+?)\s*\)?$")
_TRAILING_UNIT_RE = re.compile(
    r"\s*(?:dollars?|votes?|plays?|laps?|meters?|minutes?|hours?|seconds?|"
    r"lightsticks?|photocards?|cards?|points?|units?|songs?|sections?|percent)\s*$",
    re.IGNORECASE,
)


class MathParseError(ValueError):
    """Raised when a student answer or arithmetic expression cannot be parsed safely."""


@dataclass(frozen=True)
class AnswerCheckResult:
    """Result of comparing a student's submission against the expected answer."""

    is_correct: bool
    normalized_submission: str
    feedback: str
    misconception_tag: str | None = None


def _strip_common_wrappers(raw: str) -> str:
    cleaned = raw.strip().strip("`")
    cleaned = cleaned.replace("−", "-").replace("–", "-").replace("×", "*").replace("÷", "/")
    cleaned = _VAR_PREFIX_RE.sub("", cleaned).strip()
    cleaned = cleaned.lstrip("$").strip()
    cleaned = _TRAILING_UNIT_RE.sub("", cleaned).strip()
    return cleaned


def parse_rational(raw: str) -> tuple[Fraction, bool]:
    """Parse an integer, decimal, simple fraction, or mixed number.

    Returns:
        ``(value, was_simplified)`` where ``was_simplified`` is False only when
        the student entered a reducible fraction such as ``4/6``.
    """
    cleaned = _strip_common_wrappers(raw).replace(",", "")
    if not cleaned:
        raise MathParseError("The answer was empty after removing formatting.")

    mixed = _MIXED_FRAC_RE.match(cleaned)
    if mixed:
        whole, num, den = int(mixed.group(1)), int(mixed.group(2)), int(mixed.group(3))
        if den == 0:
            raise MathParseError("A fraction denominator cannot be zero.")
        sign = -1 if whole < 0 else 1
        value = Fraction(sign * (abs(whole) * den + num), den)
        return value, math.gcd(num, den) == 1

    frac = _SIMPLE_FRAC_RE.match(cleaned)
    if frac:
        num, den = int(frac.group(1)), int(frac.group(2))
        if den == 0:
            raise MathParseError("A fraction denominator cannot be zero.")
        return Fraction(num, den), math.gcd(abs(num), abs(den)) == 1 and den > 0

    if _DECIMAL_NUM_RE.match(cleaned):
        return Fraction(cleaned), True

    raise MathParseError(
        f"Could not read '{raw}' as a number or fraction. "
        "Use a format like '3/4', '1 1/2', '0.75', or '12'."
    )


def parse_ratio(raw: str) -> tuple[int, int, bool]:
    """Parse a two-part ratio like ``2:3`` or ``2 to 3``.

    Returns:
        ``(simplified_a, simplified_b, was_already_simplified)``.
    """
    cleaned = _strip_common_wrappers(raw)
    match = _RATIO_RE.match(cleaned)
    if not match:
        raise MathParseError(
            f"Could not read '{raw}' as a ratio. Write it with a colon, like '2:3'."
        )
    left, right = int(match.group(1)), int(match.group(2))
    if left <= 0 or right <= 0:
        raise MathParseError("Both parts of a mystery ratio must be positive whole numbers.")
    divisor = math.gcd(left, right)
    return left // divisor, right // divisor, divisor == 1


def parse_coordinate(raw: str) -> tuple[Fraction, Fraction]:
    """Parse an ordered pair like ``(3, -2)`` or ``3, -2``."""
    cleaned = raw.strip().strip("`").replace("−", "-").replace("–", "-")
    match = _COORD_RE.match(cleaned)
    if not match:
        raise MathParseError(
            f"Could not read '{raw}' as a coordinate pair. Write it as '(x, y)', like '(3, -2)'."
        )
    x_val, _ = parse_rational(match.group(1))
    y_val, _ = parse_rational(match.group(2))
    return x_val, y_val


def _format_fraction(value: Fraction) -> str:
    if value.denominator == 1:
        return str(value.numerator)
    return f"{value.numerator}/{value.denominator}"


def check_student_answer(
    *,
    student_answer: str,
    expected_answer: str,
    answer_format: AnswerFormat,
    require_simplified: bool = True,
) -> AnswerCheckResult:
    """Deterministically verify a student's answer and diagnose common errors.

    Never includes ``expected_answer`` in the returned feedback when incorrect,
    so the agent cannot accidentally spoil an unsolved clue.
    """
    if answer_format == "fraction":
        got, simplified = parse_rational(student_answer)
        want, _ = parse_rational(expected_answer)
        norm = _format_fraction(got)
        if got == want:
            if require_simplified and not simplified:
                return AnswerCheckResult(
                    is_correct=False,
                    normalized_submission=student_answer.strip(),
                    feedback=(
                        "So close! Your fraction has the exact right value, "
                        "but it still needs to be simplified to lowest terms. "
                        "Divide the top and bottom by their greatest common factor."
                    ),
                    misconception_tag="unsimplified_fraction",
                )
            return AnswerCheckResult(
                is_correct=True,
                normalized_submission=norm,
                feedback="Spot on! Your fraction matches the clue lock exactly.",
            )
        if got == 1 - want and 0 < want < 1:
            return AnswerCheckResult(
                is_correct=False,
                normalized_submission=norm,
                feedback=(
                    "You are right on the edge of it! Double-check whether the clue asks "
                    "for the part used or the part left over from the whole."
                ),
                misconception_tag="complement_confusion",
            )
        if got != 0 and want != 0 and got == Fraction(1, want):
            return AnswerCheckResult(
                is_correct=False,
                normalized_submission=norm,
                feedback=(
                    "Nice try! It looks like your numerator and denominator might be flipped. "
                    "Check which number goes on top and which goes on the bottom."
                ),
                misconception_tag="inverted_fraction",
            )
        return AnswerCheckResult(
            is_correct=False,
            normalized_submission=norm,
            feedback=(
                "Not quite yet! Check that you used a common denominator when adding or "
                "subtracting, or double-check each multiplication step."
            ),
            misconception_tag="fraction_arithmetic",
        )

    if answer_format == "ratio":
        got_a, got_b, simplified = parse_ratio(student_answer)
        want_a, want_b, _ = parse_ratio(expected_answer)
        if (got_a, got_b) == (want_a, want_b):
            if require_simplified and not simplified:
                return AnswerCheckResult(
                    is_correct=False,
                    normalized_submission=student_answer.strip(),
                    feedback=(
                        "Awesome match! Your ratio is equivalent, so just simplify both "
                        "sides by dividing by their greatest common factor."
                    ),
                    misconception_tag="unsimplified_ratio",
                )
            return AnswerCheckResult(
                is_correct=True,
                normalized_submission=f"{got_a}:{got_b}",
                feedback="Nailed it! That simplified ratio unlocks the studio clue.",
            )
        if (got_a, got_b) == (want_b, want_a):
            return AnswerCheckResult(
                is_correct=False,
                normalized_submission=f"{got_a}:{got_b}",
                feedback=(
                    "Almost! You found the right numbers, but the ratio order is swapped. "
                    "Re-read which group comes first in the question."
                ),
                misconception_tag="reversed_ratio",
            )
        return AnswerCheckResult(
            is_correct=False,
            normalized_submission=f"{got_a}:{got_b}",
            feedback=(
                "Not quite! Re-check the count for each group before writing the ratio, "
                "and make sure both numbers stay in the same order."
            ),
            misconception_tag="ratio_scaling",
        )

    if answer_format == "percentage":
        cleaned = _strip_common_wrappers(student_answer)
        had_pct = cleaned.endswith("%") or "percent" in student_answer.lower()
        cleaned_num = cleaned.rstrip("%").strip()
        got, _ = parse_rational(cleaned_num)
        want, _ = parse_rational(expected_answer.rstrip("%").strip())
        # If a student writes 0.25 without '%' when expecting 25%, give a helpful nudge.
        if not had_pct and got * 100 == want and want >= 1:
            return AnswerCheckResult(
                is_correct=False,
                normalized_submission=_format_fraction(got),
                feedback=(
                    "Great decimal work! Remember to convert your decimal to a percent "
                    "by multiplying by 100 and adding the % sign."
                ),
                misconception_tag="decimal_instead_of_percent",
            )
        if got == want:
            return AnswerCheckResult(
                is_correct=True,
                normalized_submission=f"{_format_fraction(got)}%",
                feedback="Exact match! Your percentage cracked the radio booth code.",
            )
        return AnswerCheckResult(
            is_correct=False,
            normalized_submission=f"{_format_fraction(got)}%",
            feedback=(
                "Not quite! Remember that percent means 'out of 100'. "
                "Double-check your part, your whole, and whether the value grew or dropped."
            ),
            misconception_tag="percentage_calculation",
        )

    if answer_format == "number":
        cleaned = _strip_common_wrappers(student_answer).rstrip("%").strip()
        got, _ = parse_rational(cleaned)
        want, _ = parse_rational(expected_answer)
        norm = _format_fraction(got)
        if got == want:
            return AnswerCheckResult(
                is_correct=True,
                normalized_submission=norm,
                feedback="Bullseye! Your exact answer popped the clue lock right open.",
            )
        if got == -want and want != 0:
            return AnswerCheckResult(
                is_correct=False,
                normalized_submission=norm,
                feedback=(
                    "So close! Check your positive and negative signs when moving terms "
                    "across the equals sign."
                ),
                misconception_tag="sign_error",
            )
        if abs(got - want) <= Fraction(1, 1):
            return AnswerCheckResult(
                is_correct=False,
                normalized_submission=norm,
                feedback=(
                    "You are super close! Re-check your final arithmetic step for a tiny "
                    "addition, subtraction, or rounding slip."
                ),
                misconception_tag="near_miss_arithmetic",
            )
        return AnswerCheckResult(
            is_correct=False,
            normalized_submission=norm,
            feedback=(
                "Not quite yet! Try plugging your answer back into the original story "
                "problem to see which step drifted off."
            ),
            misconception_tag="numeric_calculation",
        )

    if answer_format == "coordinate":
        got_x, got_y = parse_coordinate(student_answer)
        want_x, want_y = parse_coordinate(expected_answer)
        norm = f"({_format_fraction(got_x)}, {_format_fraction(got_y)})"
        if (got_x, got_y) == (want_x, want_y):
            return AnswerCheckResult(
                is_correct=True,
                normalized_submission=norm,
                feedback="Clean landing! You pinpointed the exact spot on the rink grid.",
            )
        if (got_x, got_y) == (want_y, want_x):
            return AnswerCheckResult(
                is_correct=False,
                normalized_submission=norm,
                feedback=(
                    "Almost! It looks like your x and y coordinates are swapped. "
                    "Remember: glide left or right (x) first, then up or down (y)."
                ),
                misconception_tag="swapped_coordinates",
            )
        if abs(got_x) == abs(want_x) and abs(got_y) == abs(want_y):
            return AnswerCheckResult(
                is_correct=False,
                normalized_submission=norm,
                feedback=(
                    "Right distance from center ice, just the wrong sign on one or both "
                    "coordinates! Double-check which axis you reflected or moved across."
                ),
                misconception_tag="coordinate_sign_error",
            )
        if got_x == want_x or got_y == want_y:
            axis_ok = "x" if got_x == want_x else "y"
            axis_fix = "y" if got_x == want_x else "x"
            return AnswerCheckResult(
                is_correct=False,
                normalized_submission=norm,
                feedback=(
                    f"Halfway there! Your {axis_ok}-coordinate is right, "
                    f"so take another look at your {axis_fix}-coordinate."
                ),
                misconception_tag="single_axis_error",
            )
        return AnswerCheckResult(
            is_correct=False,
            normalized_submission=norm,
            feedback=(
                "Not quite on that spot yet! Trace each move starting from the given "
                "point on the (x, y) rink grid, one axis at a time."
            ),
            misconception_tag="coordinate_calculation",
        )

    raise MathParseError(f"Unsupported answer format: '{answer_format}'.")


def _eval_ast_node(node: ast.AST) -> Fraction:
    if isinstance(node, ast.Expression):
        return _eval_ast_node(node.body)
    if (
        isinstance(node, ast.Constant)
        and isinstance(node.value, int | float)
        and not isinstance(node.value, bool)
    ):
        if isinstance(node.value, float) and not math.isfinite(node.value):
            raise MathParseError("Non-finite numbers are not allowed.")
        return Fraction(str(node.value))
    if isinstance(node, ast.UnaryOp):
        operand = _eval_ast_node(node.operand)
        if isinstance(node.op, ast.UAdd):
            return operand
        if isinstance(node.op, ast.USub):
            return -operand
        raise MathParseError("Only unary '+' and '-' are supported.")
    if isinstance(node, ast.BinOp):
        left = _eval_ast_node(node.left)
        right = _eval_ast_node(node.right)
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if isinstance(node.op, ast.Div):
            if right == 0:
                raise MathParseError("Division by zero is undefined.")
            return left / right
        if isinstance(node.op, ast.FloorDiv):
            if right == 0:
                raise MathParseError("Floor division by zero is undefined.")
            return Fraction(left // right)
        if isinstance(node.op, ast.Mod):
            if right == 0:
                raise MathParseError("Modulo by zero is undefined.")
            return left % right
        if isinstance(node.op, ast.Pow):
            if right.denominator != 1 or abs(right.numerator) > _MAX_EXPONENT:
                raise MathParseError(
                    f"Exponents must be whole numbers between -{_MAX_EXPONENT} and {_MAX_EXPONENT}."
                )
            if left == 0 and right.numerator < 0:
                raise MathParseError("Cannot raise zero to a negative power.")
            return left**right.numerator
        raise MathParseError("Unsupported arithmetic operator.")
    raise MathParseError(
        "Only numeric literals, parentheses, and +, -, *, /, //, %, ** are allowed "
        "(no variables, names, or function calls)."
    )


def evaluate_safe_expression(expression: str) -> tuple[str, float]:
    """Safely evaluate a pure arithmetic expression using an AST allowlist.

    Returns:
        ``(exact_fraction_str, rounded_decimal_float)``.
    """
    normalized = (
        expression.strip().replace("−", "-").replace("×", "*").replace("÷", "/").replace("^", "**")
    )
    if not normalized:
        raise MathParseError("Expression cannot be empty.")
    try:
        tree = ast.parse(normalized, mode="eval")
    except SyntaxError as exc:
        raise MathParseError(f"Invalid arithmetic syntax in '{expression}'.") from exc

    node_count = sum(1 for _ in ast.walk(tree))
    if node_count > _MAX_AST_NODES:
        raise MathParseError("Expression is too complex; split it into smaller steps.")

    result = _eval_ast_node(tree)
    return _format_fraction(result), round(float(result), 6)
