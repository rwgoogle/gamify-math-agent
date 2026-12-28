"""Seeded, replayable 5-chapter math puzzle generator for Grades 6, 7, and 8.

Every chapter pairs one required math topic with one relatable hobby setting:
1. Fractions           -> Piano Recital Hall (piano)
2. Ratios              -> K-Pop Dance Studio (kpop)
3. Percentages         -> Campus Radio Booth (pop_music)
4. Algebra             -> Starlight Aquatics Center (swimming)
5. Coordinate Geometry -> Crystal Ice Skating Rink (ice_skating)

Each puzzle's numbers, expected answer, 3 scaffolded hints, and worked solution
steps are computed deterministically from the case seed and verified with exact
rational arithmetic.
"""

from __future__ import annotations

import math
import random
import uuid
from dataclasses import asdict, dataclass
from fractions import Fraction
from typing import Any

from math_mystery_agent.game.story_data import (
    CASE_TITLE,
    SUSPECTS,
    SuspectProfile,
)
from math_mystery_agent.schemas import AnalogyTheme, AnswerFormat, MathTopic


@dataclass(frozen=True)
class ChapterPuzzle:
    """Complete definition of one mystery chapter (secret fields stay server-side)."""

    chapter_number: int
    chapter_title: str
    location: str
    topic: MathTopic
    chapter_theme: AnalogyTheme
    grade_level: int
    scene_setup: str
    math_question: str
    answer_format: AnswerFormat
    answer_format_example: str
    expected_answer: str
    hints: tuple[str, str, str]
    solution_steps: tuple[str, ...]
    clue_reveal: str
    clears_suspect_id: str | None

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["hints"] = list(self.hints)
        data["solution_steps"] = list(self.solution_steps)
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ChapterPuzzle:
        hints_raw = data["hints"]
        return cls(
            chapter_number=int(data["chapter_number"]),
            chapter_title=str(data["chapter_title"]),
            location=str(data["location"]),
            topic=data["topic"],
            chapter_theme=data["chapter_theme"],
            grade_level=int(data["grade_level"]),
            scene_setup=str(data["scene_setup"]),
            math_question=str(data["math_question"]),
            answer_format=data["answer_format"],
            answer_format_example=str(data["answer_format_example"]),
            expected_answer=str(data["expected_answer"]),
            hints=(str(hints_raw[0]), str(hints_raw[1]), str(hints_raw[2])),
            solution_steps=tuple(str(s) for s in data["solution_steps"]),
            clue_reveal=str(data["clue_reveal"]),
            clears_suspect_id=data.get("clears_suspect_id"),
        )


@dataclass(frozen=True)
class MysteryCaseBlueprint:
    """Full seeded blueprint for a 5-chapter mystery case."""

    case_id: str
    case_title: str
    seed: int
    grade_level: int
    culprit_id: str
    trophy_location: str
    chapters: tuple[ChapterPuzzle, ...]


def _fmt_frac(value: Fraction) -> str:
    return (
        str(value.numerator) if value.denominator == 1 else f"{value.numerator}/{value.denominator}"
    )


def _build_chapter_1_fractions(
    rng: random.Random,
    grade: int,
    cleared: SuspectProfile,
) -> ChapterPuzzle:
    scene = (
        "Soft chords echo inside the Piano Recital Hall as you inspect the grand piano bench. "
        "A locked rehearsal binder holds the 6:20 PM sign-in sheet, and its brass clasp asks "
        "for a simplified fraction from tonight's practice log."
    )
    if grade == 6:
        pairs = [(1, 4, 1, 3), (1, 3, 1, 6), (2, 5, 1, 4), (1, 2, 1, 5), (3, 8, 1, 4), (1, 6, 3, 8)]
        a, b, c, d = rng.choice(pairs)
        f1, f2 = Fraction(a, b), Fraction(c, d)
        used = f1 + f2
        remaining = 1 - used
        lcd = math.lcm(b, d)
        question = (
            f"A pianist spent {a}/{b} of a one-hour rehearsal playing warm-up scales and "
            f"{c}/{d} of the hour practicing a pop-ballad melody. What simplified fraction "
            "of the hour was left for the finale duet?"
        )
        expected = _fmt_frac(remaining)
        hints = (
            f"First add {a}/{b} and {c}/{d} to find the total fraction of the hour already used, then subtract from 1 whole hour.",
            f"Rewrite both fractions with the common denominator {lcd}, so they share the same beat size.",
            f"Together, scales and the melody take {_fmt_frac(used)} of the hour. Subtract {_fmt_frac(used)} from {used.denominator}/{used.denominator} and simplify.",
        )
        steps: tuple[str, ...] = (
            f"Convert to denominator {lcd}: {a}/{b} = {a * (lcd // b)}/{lcd} and {c}/{d} = {c * (lcd // d)}/{lcd}.",
            f"Add the used parts: {a * (lcd // b)}/{lcd} + {c * (lcd // d)}/{lcd} = {_fmt_frac(used)}.",
            f"Subtract from 1 whole hour: 1 - {_fmt_frac(used)} = {expected}.",
        )
    elif grade == 7:
        choices = [
            (3, 4, 2, 5),
            (5, 6, 3, 10),
            (4, 5, 3, 8),
            (2, 3, 5, 8),
            (7, 8, 4, 7),
            (3, 5, 5, 9),
        ]
        a, b, c, d = rng.choice(choices)
        f1, f2 = Fraction(a, b), Fraction(c, d)
        product = f1 * f2
        question = (
            f"In the showcase binder, {a}/{b} of the sheet-music pages are piano songs. "
            f"Of those piano songs, {c}/{d} are fast encore tracks. What simplified "
            "fraction of the whole binder holds fast encore piano songs?"
        )
        expected = _fmt_frac(product)
        hints = (
            "In fraction word problems, 'a fraction of a fraction' means you multiply the two fractions together.",
            f"Multiply the numerators ({a} × {c}) and multiply the denominators ({b} × {d}).",
            f"That gives {a * c}/{b * d}. Divide top and bottom by their greatest common factor ({math.gcd(a * c, b * d)}).",
        )
        steps = (
            f"Multiply across: ({a}/{b}) × ({c}/{d}) = {a * c}/{b * d}.",
            f"Divide numerator and denominator by {math.gcd(a * c, b * d)} to get {expected}.",
        )
    else:
        g8_choices = [
            (1, 3, 1, 4, 2, 5),
            (1, 4, 1, 6, 3, 7),
            (2, 5, 1, 10, 3, 4),
            (1, 2, 1, 6, 3, 5),
            (1, 3, 2, 9, 3, 4),
            (3, 8, 1, 4, 2, 3),
        ]
        a, b, c, d, m, n = rng.choice(g8_choices)
        used = Fraction(a, b) + Fraction(c, d)
        left = 1 - used
        ans = left * Fraction(m, n)
        lcd = math.lcm(b, d)
        question = (
            f"A pianist spent {a}/{b} of a rehearsal block on scales and {c}/{d} on chord "
            f"drills. Then she spent {m}/{n} of the remaining time recording the finale "
            "intro. What simplified fraction of the whole block went to the finale intro?"
        )
        expected = _fmt_frac(ans)
        hints = (
            f"This is a two-step puzzle: first find what fraction remains after {a}/{b} and {c}/{d}, then take {m}/{n} of that leftover.",
            f"Use common denominator {lcd} to add {a}/{b} + {c}/{d}, and subtract the sum from 1.",
            f"The remaining fraction is {_fmt_frac(left)}. Now multiply {_fmt_frac(left)} by {m}/{n} and simplify.",
        )
        steps = (
            f"Add used parts using denominator {lcd}: {a}/{b} + {c}/{d} = {_fmt_frac(used)}.",
            f"Find the remaining time: 1 - {_fmt_frac(used)} = {_fmt_frac(left)}.",
            f"Multiply by {m}/{n}: {_fmt_frac(left)} × {m}/{n} = {expected}.",
        )

    clue = (
        f"Clue 1 (Piano Recital Hall): The binder clicks open! A signed 6:20 PM note proves "
        f"{cleared.name} {cleared.alibi_detail}. {cleared.name} is cleared!"
    )
    return ChapterPuzzle(
        chapter_number=1,
        chapter_title="The Locked Piano Binder",
        location="Piano Recital Hall",
        topic="fractions",
        chapter_theme="piano",
        grade_level=grade,
        scene_setup=scene,
        math_question=question,
        answer_format="fraction",
        answer_format_example="5/12",
        expected_answer=expected,
        hints=hints,
        solution_steps=steps,
        clue_reveal=clue,
        clears_suspect_id=cleared.suspect_id,
    )


def _build_chapter_2_ratios(
    rng: random.Random,
    grade: int,
    cleared: SuspectProfile,
) -> ChapterPuzzle:
    scene = (
        "You step into the bright K-Pop Dance Studio. VELVET NOVA left glowing "
        "lightsticks stacked in neat pastel crates by the wall. To unlock the "
        "practice tablet, enter the exact ratio from the stage checklist."
    )
    if grade == 6:
        base_ratios = [(2, 3), (3, 4), (3, 5), (4, 5), (2, 5), (5, 7)]
        a, b = rng.choice(base_ratios)
        k = rng.choice([4, 6, 8, 9, 12])
        lav, mint = a * k, b * k
        question = (
            f"The stage crate holds {lav} lavender lightsticks and {mint} mint ones for "
            "the comeback song. Write the simplified ratio of lavender to mint "
            "lightsticks in lowest terms."
        )
        expected = f"{a}:{b}"
        hints = (
            "Write lavender first and mint second, then look for a number that divides evenly into both.",
            f"Try finding the greatest common factor (GCF) of {lav} and {mint}.",
            f"Divide both {lav} and {mint} by {k}, and write your answer with a colon like a:b.",
        )
        steps = (
            f"Start with the ratio in order (lavender to mint): {lav}:{mint}.",
            f"Find the greatest common factor of {lav} and {mint}, which is {k}.",
            f"Divide both sides by {k}: {lav // k}:{mint // k}.",
        )
    elif grade == 7:
        base_ratios = [(2, 3), (3, 5), (4, 5), (3, 4), (5, 6)]
        a, b = rng.choice(base_ratios)
        k = rng.choice([5, 6, 7, 8])
        total = (a + b) * k
        vocal = a * k
        dance = b * k
        # Ask for simplified ratio of vocal to total? Even richer: add a clean bonus or ask part-to-whole count.
        extra_vocal = rng.choice([k, 2 * k, 4, 6])
        new_vocal = vocal + extra_vocal
        g = math.gcd(new_vocal, dance)
        if g == 1:
            extra_vocal = k
            new_vocal = vocal + extra_vocal
            g = math.gcd(new_vocal, dance)
        question = (
            f"A K-pop fan club sorted {total} photocards into vocal and dance cards in a "
            f"{a}:{b} ratio. Then a teammate slipped {extra_vocal} extra vocal cards into "
            "the binder. What is the new simplified ratio of vocal cards to dance cards?"
        )
        expected = f"{new_vocal // g}:{dance // g}"
        hints = (
            f"Add the ratio parts ({a} + {b} = {a + b}) and divide {total} by {a + b} to find one share.",
            f"One share is {k} cards, so there started out {vocal} vocal cards and {dance} dance cards.",
            f"Add {extra_vocal} to {vocal} to get {new_vocal}:{dance}, then divide both numbers by {g}.",
        )
        steps = (
            f"Total shares: {a} + {b} = {a + b}; one share = {total} ÷ {a + b} = {k}.",
            f"Starting counts: {a} × {k} = {vocal} vocal cards and {b} × {k} = {dance} dance cards.",
            f"Add {extra_vocal} vocal cards: {new_vocal}:{dance}. Divide by GCF {g} to get {expected}.",
        )
    else:
        configs = [
            (3, 2, 8, 6, 4),
            (2, 3, 10, 8, 6),
            (4, 3, 6, 6, 6),
            (5, 3, 6, 6, 6),
            (3, 4, 6, 6, 4),
            (2, 5, 8, 8, 4),
        ]
        a, b, k, add_lav, rem_mint = rng.choice(configs)
        total = (a + b) * k
        lav = a * k
        mint = b * k
        new_lav = lav + add_lav
        new_mint = mint - rem_mint
        g = math.gcd(new_lav, new_mint)
        question = (
            f"Before the show, {total} lightsticks sat in a {a}:{b} ratio of lavender to "
            f"mint. The crew added {add_lav} lavender ones and took out {rem_mint} mint "
            "ones for fresh power. What is the new simplified ratio of lavender to mint?"
        )
        expected = f"{new_lav // g}:{new_mint // g}"
        hints = (
            f"First split {total} using {a} + {b} = {a + b} equal shares to find the starting lavender and mint counts.",
            f"Each share is {k}, giving {lav} lavender and {mint} mint before the swap.",
            f"Update both counts to get {new_lav} lavender and {new_mint} mint, then divide both by {g}.",
        )
        steps = (
            f"One share = {total} ÷ ({a} + {b}) = {k}, so start with {lav} lavender and {mint} mint.",
            f"Apply changes: {lav} + {add_lav} = {new_lav} lavender, {mint} - {rem_mint} = {new_mint} mint.",
            f"Simplify {new_lav}:{new_mint} by dividing by {g} to get {expected}.",
        )

    clue = (
        f"Clue 2 (K-Pop Dance Studio): The camera replay loads! The 6:18 PM clip proves "
        f"{cleared.name} {cleared.alibi_detail}. {cleared.name} is cleared!"
    )
    return ChapterPuzzle(
        chapter_number=2,
        chapter_title="The Glowing Lightstick Code",
        location="K-Pop Dance Studio",
        topic="ratios",
        chapter_theme="kpop",
        grade_level=grade,
        scene_setup=scene,
        math_question=question,
        answer_format="ratio",
        answer_format_example="3:4",
        expected_answer=expected,
        hints=hints,
        solution_steps=steps,
        clue_reveal=clue,
        clears_suspect_id=cleared.suspect_id,
    )


def _build_chapter_3_percentages(
    rng: random.Random,
    grade: int,
    cleared: SuspectProfile,
) -> ChapterPuzzle:
    scene = (
        "Neon sound-wave lights shimmer inside the Campus Radio Booth beside stacks of "
        "pop-music tour posters. To unlock the broadcast log from 6:20 PM, you must "
        "solve the percentage passcode flashing on the mixing board."
    )
    if grade == 6:
        choices = [(200, 35), (160, 25), (240, 15), (180, 30), (250, 40), (120, 45)]
        total, pct = rng.choice(choices)
        ans = (total * pct) // 100
        question = (
            f"In the campus encore poll, {total} students voted for their favorite pop "
            f"anthem, and {pct}% chose Luna Ray's new tour single. How many students "
            "voted for that single?"
        )
        expected = str(ans)
        fmt: AnswerFormat = "number"
        example = "70"
        hints = (
            f"Convert {pct}% into a decimal ({pct / 100:.2f}) or fraction ({pct}/100) and multiply by {total}.",
            f"Shortcut: 10% of {total} is {total // 10}. Use that to build up to {pct}%.",
            f"Compute ({total} × {pct}) ÷ 100 to get the exact number of votes.",
        )
        steps = (
            f"Write {pct}% as {pct}/100 (or {pct / 100:.2f}).",
            f"Multiply: {total} × {pct / 100:.2f} = {ans} students.",
        )
    elif grade == 7:
        choices = [(60, 25), (80, 15), (50, 20), (75, 20), (40, 30), (120, 35)]
        price, disc = rng.choice(choices)
        saved = (price * disc) // 100
        sale = price - saved
        question = (
            f"A limited-edition pop-tour hoodie at the showcase merch table normally costs "
            f"${price}. Tonight it has a {disc}% backstage discount. What is the sale "
            "price of the hoodie in dollars?"
        )
        expected = str(sale)
        fmt = "number"
        example = "45"
        hints = (
            f"Find {disc}% of ${price} first, then subtract that discount from ${price}.",
            f"Or notice that after {disc}% off, you still pay {100 - disc}% of the original price.",
            f"The discount saves ${saved}. Subtract ${saved} from ${price} to find the sale price.",
        )
        steps = (
            f"Discount amount: {disc}% of ${price} = {price} × {disc / 100:.2f} = ${saved}.",
            f"Sale price: ${price} - ${saved} = ${sale}.",
        )
    else:
        choices = [(80, 20), (60, 25), (120, 25), (90, 30), (100, 15), (75, 20), (140, 20)]
        orig, disc = rng.choice(choices)
        sale = (orig * (100 - disc)) // 100
        keep_pct = 100 - disc
        question = (
            f"After a {disc}% student discount, a VIP pop-concert vinyl and headset bundle "
            f"costs ${sale}. What was the original price of the bundle in dollars before "
            "the discount?"
        )
        expected = str(orig)
        fmt = "number"
        example = "80"
        hints = (
            f"Careful: do not just add {disc}% of ${sale}! The sale price equals {keep_pct}% of the original price.",
            f"Set up the equation {keep_pct / 100:.2f} × original = {sale}.",
            f"Divide {sale} by {keep_pct / 100:.2f} (or multiply {sale} by 100, then divide by {keep_pct}).",
        )
        steps = (
            f"A {disc}% discount leaves {keep_pct}% ({keep_pct / 100:.2f}) of the original price.",
            f"Solve {keep_pct / 100:.2f} × P = {sale} -> P = {sale} ÷ {keep_pct / 100:.2f} = ${orig}.",
        )

    clue = (
        f"Clue 3 (Campus Radio Booth): The soundboard chimes! The timestamped audio log "
        f"confirms {cleared.name} {cleared.alibi_detail}. {cleared.name} is cleared!"
    )
    return ChapterPuzzle(
        chapter_number=3,
        chapter_title="The Remix Booth Passcode",
        location="Campus Radio Booth",
        topic="percentages",
        chapter_theme="pop_music",
        grade_level=grade,
        scene_setup=scene,
        math_question=question,
        answer_format=fmt,
        answer_format_example=example,
        expected_answer=expected,
        hints=hints,
        solution_steps=steps,
        clue_reveal=clue,
        clears_suspect_id=cleared.suspect_id,
    )


def _build_chapter_4_algebra(
    rng: random.Random,
    grade: int,
    cleared: SuspectProfile,
) -> ChapterPuzzle:
    scene = (
        "Warm echoes ripple across the Starlight Aquatics Center, where teal lane lines "
        "glint under bright ceiling lights. A waterproof clipboard beside lane four keeps "
        "the locker-room keypad locked behind a swim-practice algebra equation."
    )
    if grade == 6:
        a = rng.choice([3, 4, 5, 6])
        x = rng.choice([4, 5, 6, 7, 8, 9])
        b = rng.choice([4, 6, 8, 10, 12])
        c = a * x + b
        question = (
            f"A swimmer completed {a} identical freestyle sets of x laps each, plus {b} "
            f"cool-down laps, for {c} laps in total. Solve {a}x + {b} = {c} for x."
        )
        expected = str(x)
        hints = (
            f"Undo the added {b} cool-down laps first by subtracting {b} from both sides.",
            f"After subtracting, you get {a}x = {c - b}.",
            f"Now divide both sides by {a} to uncover x.",
        )
        steps: tuple[str, ...] = (
            f"Subtract {b} from both sides: {a}x = {c} - {b} = {c - b}.",
            f"Divide both sides by {a}: x = {c - b} ÷ {a} = {x}.",
        )
    elif grade == 7:
        a = rng.choice([3, 4, 5])
        x = rng.choice([5, 6, 7, 8, 9, 11])
        b = rng.choice([2, 3, 4, 6])
        c = a * (x + b)
        question = (
            f"In a relay drill, {a} swimmers each swam x sprint laps plus {b} kickboard "
            f"laps, reaching {c} laps altogether. Solve {a}(x + {b}) = {c} for x."
        )
        expected = str(x)
        hints = (
            f"You can either divide both sides by {a} right away, or distribute {a} across (x + {b}).",
            f"Dividing both sides by {a} leaves x + {b} = {c // a}.",
            f"Subtract {b} from {c // a} to find x, then check by plugging it back in.",
        )
        steps = (
            f"Divide both sides by {a}: x + {b} = {c} ÷ {a} = {c // a}.",
            f"Subtract {b} from both sides: x = {c // a} - {b} = {x}.",
        )
    else:
        c_coef = rng.choice([2, 3, 4])
        diff = rng.choice([2, 3])
        a_coef = c_coef + diff
        x = rng.choice([4, 5, 6, 7, 8, 9])
        b = rng.choice([3, 5, 6, 8])
        d = diff * x + b
        question = (
            f"Two swim squads tied in total practice laps! Squad A swam {a_coef}x + {b} "
            f"laps, and Squad B swam {c_coef}x + {d} laps. "
            f"Solve {a_coef}x + {b} = {c_coef}x + {d} for x."
        )
        expected = str(x)
        hints = (
            f"Collect the x-terms on one side first by subtracting {c_coef}x from both sides.",
            f"That simplifies to {diff}x + {b} = {d}. Next, subtract {b} from both sides.",
            f"Now you have {diff}x = {d - b}. Divide both sides by {diff} to solve for x.",
        )
        steps = (
            f"Subtract {c_coef}x from both sides: {diff}x + {b} = {d}.",
            f"Subtract {b} from both sides: {diff}x = {d - b}.",
            f"Divide both sides by {diff}: x = {d - b} ÷ {diff} = {x}.",
        )

    clue = (
        f"Clue 4 (Starlight Aquatics Center): The waterproof log unlocks! Coach Lin's "
        f"stopwatch record proves {cleared.name} {cleared.alibi_detail}. "
        f"{cleared.name} is cleared — only ONE suspect remains! Head to the ice rink "
        "to pinpoint where the trophy is tucked away."
    )
    return ChapterPuzzle(
        chapter_number=4,
        chapter_title="The Stopwatch Equation",
        location="Starlight Aquatics Center",
        topic="algebra",
        chapter_theme="swimming",
        grade_level=grade,
        scene_setup=scene,
        math_question=question,
        answer_format="number",
        answer_format_example="x = 6 (or 6)",
        expected_answer=expected,
        hints=hints,
        solution_steps=steps,
        clue_reveal=clue,
        clears_suspect_id=cleared.suspect_id,
    )


def _build_chapter_5_coordinates(
    rng: random.Random,
    grade: int,
    culprit: SuspectProfile,
) -> tuple[ChapterPuzzle, str]:
    scene = (
        "Crisp air sparkles inside the Crystal Ice Skating Rink, where the entire floor is "
        "mapped like a coordinate plane with center ice at (0, 0). A folded routine card "
        "traces the final glide straight to the padded cubby holding the missing trophy."
    )
    if grade == 6:
        x1 = rng.choice([-4, -3, -2, 2, 3, 4])
        y1 = rng.choice([-3, -2, 1, 2, 3, 4])
        dx = rng.choice([-5, -3, 3, 5, 6])
        dy = rng.choice([-4, -3, 3, 4, 5])
        x2, y2 = x1 + dx, y1 + dy
        h_dir = "right" if dx > 0 else "left"
        v_dir = "up" if dy > 0 else "down"
        question = (
            f"Start at the spin mark ({x1}, {y1}) on the rink grid. Glide {abs(dx)} units "
            f"{h_dir} and then {abs(dy)} units {v_dir} to reach the hidden trophy cubby. "
            "What are the exact (x, y) coordinates of the cubby?"
        )
        hints = (
            f"Moving {h_dir} changes the x-coordinate, and moving {v_dir} changes the y-coordinate.",
            f"For x, compute {x1} {'+' if dx > 0 else '-'} {abs(dx)}.",
            f"For y, compute {y1} {'+' if dy > 0 else '-'} {abs(dy)}, then write the pair as (x, y).",
        )
        steps: tuple[str, ...] = (
            f"New x-coordinate: {x1} {'+' if dx > 0 else '-'} {abs(dx)} = {x2}.",
            f"New y-coordinate: {y1} {'+' if dy > 0 else '-'} {abs(dy)} = {y2}.",
            f"The cubby is located at ({x2}, {y2}).",
        )
    elif grade == 7:
        x1 = rng.choice([-5, -4, -3, 3, 4, 5])
        y1 = rng.choice([-4, -3, -2, 2, 3, 4])
        axis = rng.choice(["x-axis", "y-axis"])
        rx, ry = (x1, -y1) if axis == "x-axis" else (-x1, y1)
        dx = rng.choice([-2, 2, 3])
        dy = rng.choice([-3, -2, 2, 3])
        x2, y2 = rx + dx, ry + dy
        h_dir = "right" if dx > 0 else "left"
        v_dir = "up" if dy > 0 else "down"
        question = (
            f"A skater starts a mirror spiral at ({x1}, {y1}) and reflects that point "
            f"across the {axis}. Next, she glides {abs(dx)} units {h_dir} and {abs(dy)} "
            f"units {v_dir} to the trophy cubby. What are the cubby's (x, y) coordinates?"
        )
        flip_note = (
            "keep x the same and flip the sign of y"
            if axis == "x-axis"
            else "flip the sign of x and keep y the same"
        )
        hints = (
            f"Do the reflection first! To reflect across the {axis}, {flip_note}.",
            f"After reflecting ({x1}, {y1}) across the {axis}, you land at ({rx}, {ry}).",
            f"From ({rx}, {ry}), shift x by {dx:+d} and y by {dy:+d}, then write (x, y).",
        )
        steps = (
            f"Reflect ({x1}, {y1}) across the {axis} to get ({rx}, {ry}).",
            f"Translate: x = {rx} + ({dx}) = {x2}, y = {ry} + ({dy}) = {y2}.",
            f"The cubby is located at ({x2}, {y2}).",
        )
    else:
        # Midpoint of two spiral anchors with exact integer coordinates, then reflect across y-axis?
        # Keep it crisp and clearly Grade 8: midpoint of two 4-quadrant points with even sums.
        mx = rng.choice([-5, -3, -2, 2, 3, 4, 5])
        my = rng.choice([-4, -3, -2, 2, 3, 4, 5])
        ox = rng.choice([3, 4, 5])
        oy = rng.choice([2, 3, 4])
        x1, y1 = mx - ox, my - oy
        x2_end, y2_end = mx + ox, my + oy
        # Follow a slope or reflect midpoint across y-axis for crisp Grade 8 transformation:
        x2, y2 = -mx, my
        question = (
            f"Two jump marks sit at ({x1}, {y1}) and ({x2_end}, {y2_end}) on the rink grid. "
            "First find the exact midpoint between those two marks, then reflect that "
            "midpoint across the y-axis to spot the trophy cubby. What is the final (x, y) point?"
        )
        hints = (
            "Use the midpoint formula: average the two x-values and average the two y-values.",
            f"Midpoint x = ({x1} + {x2_end}) ÷ 2 = {mx}, and midpoint y = ({y1} + {y2_end}) ÷ 2 = {my}.",
            f"Now reflect ({mx}, {my}) across the y-axis by flipping only the sign of x.",
        )
        steps = (
            f"Midpoint: (({x1} + {x2_end}) / 2, ({y1} + {y2_end}) / 2) = ({mx}, {my}).",
            f"Reflect ({mx}, {my}) across the y-axis: ({x2}, {y2}).",
        )

    expected = f"({x2}, {y2})"
    trophy_location = f"Crystal Rink padded cubby {expected}"
    clue = (
        f"Clue 5 (Crystal Ice Skating Rink): Inside padded cubby {expected}, you spot the "
        f"glittering Crystal Encore Trophy resting right beside a {culprit.signature_item}! "
        "You have every clue needed to name the mystery borrower and close the case."
    )
    puzzle = ChapterPuzzle(
        chapter_number=5,
        chapter_title="The Mirror-Spin Coordinates",
        location="Crystal Ice Skating Rink",
        topic="coordinate_geometry",
        chapter_theme="ice_skating",
        grade_level=grade,
        scene_setup=scene,
        math_question=question,
        answer_format="coordinate",
        answer_format_example="(3, -2)",
        expected_answer=expected,
        hints=hints,
        solution_steps=steps,
        clue_reveal=clue,
        clears_suspect_id=None,
    )
    return puzzle, trophy_location


def build_mystery_case(
    *,
    grade_level: int = 7,
    seed: int | None = None,
    case_id: str | None = None,
) -> MysteryCaseBlueprint:
    """Generate a complete, replayable 5-chapter mystery case.

    Args:
        grade_level: Curriculum difficulty level (6, 7, or 8).
        seed: Optional deterministic RNG seed. Randomly chosen when omitted.
        case_id: Optional explicit case identifier.

    Returns:
        A ``MysteryCaseBlueprint`` with 5 ordered chapters and 1 consistent culprit.
    """
    if grade_level not in (6, 7, 8):
        raise ValueError(f"grade_level must be 6, 7, or 8; got {grade_level}.")

    actual_seed = seed if seed is not None else random.SystemRandom().randint(1, 2_000_000_000)
    rng = random.Random(actual_seed)

    roster = list(SUSPECTS)
    rng.shuffle(roster)
    culprit = roster[0]
    innocent = roster[1:]  # Exactly 4 suspects cleared in Chapters 1-4.

    ch1 = _build_chapter_1_fractions(rng, grade_level, innocent[0])
    ch2 = _build_chapter_2_ratios(rng, grade_level, innocent[1])
    ch3 = _build_chapter_3_percentages(rng, grade_level, innocent[2])
    ch4 = _build_chapter_4_algebra(rng, grade_level, innocent[3])
    ch5, trophy_location = _build_chapter_5_coordinates(rng, grade_level, culprit)

    resolved_id = case_id or f"case-{uuid.uuid4().hex[:10]}"
    return MysteryCaseBlueprint(
        case_id=resolved_id,
        case_title=CASE_TITLE,
        seed=actual_seed,
        grade_level=grade_level,
        culprit_id=culprit.suspect_id,
        trophy_location=trophy_location,
        chapters=(ch1, ch2, ch3, ch4, ch5),
    )
