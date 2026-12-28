"""Deterministic Flesch-Kincaid Grade Level analyzer for Grades 6-8 text.

Uses the standard Flesch-Kincaid formulas with zero network dependencies:
- Grade Level = 0.39 * (words / sentences) + 11.8 * (syllables / words) - 15.59
- Reading Ease = 206.835 - 1.015 * (words / sentences) - 84.6 * (syllables / words)

Markdown formatting, inline code, and standalone math symbols are stripped before
scoring so equations like ``3x + 4 = 19`` or coordinates like ``(3, -2)`` do not
distort sentence counts or syllable ratios.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

ReadabilityStatus = Literal["too_simple", "on_target", "too_complex", "insufficient_text"]

# Curated syllable overrides for common domain, hobby, and irregular English words.
_SYLLABLE_OVERRIDES: dict[str, int] = {
    "academy": 4,
    "algebra": 3,
    "alibi": 3,
    "area": 3,
    "audience": 3,
    "axel": 2,
    "beautiful": 3,
    "because": 2,
    "choreography": 5,
    "chorus": 2,
    "clue": 1,
    "clues": 1,
    "comeback": 2,
    "coordinate": 4,
    "coordinates": 4,
    "create": 2,
    "created": 3,
    "crystal": 2,
    "detective": 3,
    "different": 3,
    "encore": 2,
    "equation": 3,
    "equations": 3,
    "every": 2,
    "everyone": 3,
    "everything": 3,
    "favorite": 3,
    "finale": 3,
    "fraction": 2,
    "fractions": 2,
    "freestyle": 2,
    "geometry": 4,
    "goggles": 2,
    "hour": 1,
    "hours": 1,
    "idea": 3,
    "kpop": 2,
    "lightstick": 2,
    "lightsticks": 2,
    "measure": 2,
    "measures": 2,
    "melody": 3,
    "metronome": 3,
    "midpoint": 2,
    "minute": 2,
    "minutes": 2,
    "music": 2,
    "mystery": 3,
    "people": 2,
    "percent": 2,
    "percentage": 3,
    "percentages": 4,
    "photocard": 3,
    "photocards": 3,
    "pianist": 3,
    "piano": 3,
    "playlist": 2,
    "playlists": 2,
    "queue": 1,
    "quiet": 2,
    "ratio": 3,
    "ratios": 3,
    "real": 1,
    "recital": 3,
    "rehearsal": 3,
    "rhythm": 2,
    "routine": 2,
    "schedule": 2,
    "science": 2,
    "showcase": 2,
    "something": 2,
    "sometimes": 2,
    "spiral": 2,
    "spirals": 2,
    "stopwatch": 2,
    "studio": 3,
    "suspect": 2,
    "suspects": 2,
    "trophy": 2,
    "variable": 4,
    "variables": 4,
    "video": 3,
    "violet": 3,
    "waterproof": 3,
}

_CODE_FENCE_RE = re.compile(r"```.*?```", re.DOTALL)
_INLINE_CODE_RE = re.compile(r"`([^`]*)`")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_MD_HEADER_RE = re.compile(r"^\s{0,3}#{1,6}\s+", re.MULTILINE)
_MD_BULLET_RE = re.compile(r"^\s*(?:[-*+]|\d+\.)\s+", re.MULTILINE)
_COORD_RE = re.compile(r"\(\s*-?\d+(?:\.\d+)?\s*,\s*-?\d+(?:\.\d+)?\s*\)")
_DECIMAL_RE = re.compile(r"(?<=\d)\.(?=\d)")
_ABBREV_RE = re.compile(r"\b(?:Mr|Mrs|Ms|Dr|St|vs|etc|e\.g|i\.e)\.", re.IGNORECASE)
_SENTENCE_SPLIT_RE = re.compile(r"[.!?]+(?:\s+|$)|\n+")
_WORD_RE = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?")
_VOWEL_GROUP_RE = re.compile(r"[aeiouy]+")
_HIATUS_RE = re.compile(r"(?:ia|io|eo|ua|uing|iest)")


@dataclass(frozen=True)
class ReadabilityReport:
    """Computed Flesch-Kincaid readability metrics and revision guidance."""

    flesch_kincaid_grade: float
    flesch_reading_ease: float
    word_count: int
    sentence_count: int
    syllable_count: int
    avg_words_per_sentence: float
    avg_syllables_per_word: float
    target_min_grade: float
    target_max_grade: float
    in_target_range: bool
    readability_status: ReadabilityStatus
    complex_words: tuple[str, ...]
    revision_guidance: str


def count_syllables(word: str) -> int:
    """Estimate the spoken syllable count for a single English word."""
    cleaned = re.sub(r"[^a-z]", "", word.lower())
    if not cleaned:
        return 0
    if cleaned in _SYLLABLE_OVERRIDES:
        return _SYLLABLE_OVERRIDES[cleaned]
    if len(cleaned) <= 3:
        return 1

    working = cleaned
    # Remove trailing silent -es / -ed unless voiced (e.g., wanted, landed, dances).
    if (
        working.endswith("es")
        and len(working) > 4
        and not working.endswith(("ses", "zes", "xes", "ches", "shes", "ces", "ges", "ies"))
        or working.endswith("ed")
        and len(working) > 4
        and not working.endswith(("ted", "ded", "ied"))
    ):
        working = working[:-2]

    # Remove silent trailing 'e', keeping consonant + 'le' (e.g., sparkle, table).
    if (
        working.endswith("e")
        and len(working) > 3
        and not working.endswith(("ee", "ye", "oe"))
        and not (working.endswith("le") and working[-3] not in "aeiouy")
    ):
        working = working[:-1]

    groups = _VOWEL_GROUP_RE.findall(working)
    count = len(groups)

    # Adjust for common two-syllable vowel pairs (excluding -tion/-sion/-cial/-tial).
    if not re.search(r"(?:tion|sion|cial|tial|cious|tious|gious)", cleaned):
        count += len(_HIATUS_RE.findall(working))

    # Trailing -le after a consonant is already counted via its 'e' above.
    return max(1, count)


def _normalize_prose(text: str) -> str:
    cleaned = _CODE_FENCE_RE.sub(" ", text)
    cleaned = _MD_LINK_RE.sub(r"\1", cleaned)
    cleaned = _INLINE_CODE_RE.sub(r"\1", cleaned)
    cleaned = _MD_HEADER_RE.sub("", cleaned)
    cleaned = _MD_BULLET_RE.sub("", cleaned)
    cleaned = _COORD_RE.sub(" point ", cleaned)
    cleaned = _DECIMAL_RE.sub("", cleaned)
    cleaned = _ABBREV_RE.sub(lambda m: m.group(0).replace(".", ""), cleaned)
    cleaned = cleaned.replace("K-pop", "Kpop").replace("k-pop", "kpop")
    cleaned = re.sub(r"[*_~#>|]", " ", cleaned)
    return cleaned.strip()


def analyze_readability(
    text: str,
    *,
    min_grade: float = 6.0,
    max_grade: float = 8.5,
    min_words: int = 12,
) -> ReadabilityReport:
    """Analyze prose and return a Flesch-Kincaid Grade Level report.

    Args:
        text: Candidate story scene, hint, or explanation shown to the student.
        min_grade: Lower bound of the target grade band (default 6.0).
        max_grade: Upper bound of the target grade band (default 8.5).
        min_words: Minimum alphabetic word count required for a stable score.

    Returns:
        A ``ReadabilityReport`` with metrics, status, and actionable guidance.
    """
    normalized = _normalize_prose(text)
    raw_sentences = [seg.strip() for seg in _SENTENCE_SPLIT_RE.split(normalized) if seg.strip()]
    sentences_with_words = [seg for seg in raw_sentences if _WORD_RE.search(seg)]
    words = [w for seg in sentences_with_words for w in _WORD_RE.findall(seg)]

    word_count = len(words)
    sentence_count = len(sentences_with_words)

    if word_count < min_words or sentence_count == 0:
        return ReadabilityReport(
            flesch_kincaid_grade=0.0,
            flesch_reading_ease=0.0,
            word_count=word_count,
            sentence_count=sentence_count,
            syllable_count=sum(count_syllables(w) for w in words),
            avg_words_per_sentence=round(word_count / sentence_count, 2) if sentence_count else 0.0,
            avg_syllables_per_word=0.0,
            target_min_grade=min_grade,
            target_max_grade=max_grade,
            in_target_range=False,
            readability_status="insufficient_text",
            complex_words=(),
            revision_guidance=(
                f"Text has only {word_count} words (need at least {min_words} for a reliable "
                "Flesch-Kincaid score). Expand into 2-4 clear sentences of 12-16 words each."
            ),
        )

    syllables_per_word = [count_syllables(w) for w in words]
    syllable_count = sum(syllables_per_word)
    avg_wps = word_count / sentence_count
    avg_spw = syllable_count / word_count

    fk_grade = round(max(0.0, 0.39 * avg_wps + 11.8 * avg_spw - 15.59), 2)
    fk_ease = round(max(0.0, min(100.0, 206.835 - 1.015 * avg_wps - 84.6 * avg_spw)), 2)

    seen: set[str] = set()
    complex_list: list[str] = []
    for word, syl in zip(words, syllables_per_word, strict=True):
        lower = word.lower()
        if syl >= 3 and lower not in seen:
            seen.add(lower)
            complex_list.append(lower)
    complex_words = tuple(complex_list[:8])

    if fk_grade < min_grade:
        status: ReadabilityStatus = "too_simple"
        in_range = False
        guidance = (
            f"Grade level {fk_grade} is below the {min_grade}-{max_grade} target "
            f"(avg {avg_wps:.1f} words/sentence, {avg_spw:.2f} syllables/word). "
            "Combine a few choppy sentences into 14-18 word sentences using vivid "
            "middle-school details (like rehearsal, melody, detective, or tournament) "
            "while keeping every math number unchanged."
        )
    elif fk_grade > max_grade:
        status = "too_complex"
        in_range = False
        sample = ", ".join(complex_words[:5]) if complex_words else "long words"
        guidance = (
            f"Grade level {fk_grade} is above the {min_grade}-{max_grade} target "
            f"(avg {avg_wps:.1f} words/sentence, {avg_spw:.2f} syllables/word). "
            "Split long sentences to average 11-15 words and swap 3+ syllable words "
            f"(such as: {sample}) for everyday words while keeping every math number "
            "and question unchanged."
        )
    else:
        status = "on_target"
        in_range = True
        guidance = (
            f"Grade level {fk_grade} is right inside the Grades 6-8 target band "
            f"({min_grade}-{max_grade}). Ready to share with the player."
        )

    return ReadabilityReport(
        flesch_kincaid_grade=fk_grade,
        flesch_reading_ease=fk_ease,
        word_count=word_count,
        sentence_count=sentence_count,
        syllable_count=syllable_count,
        avg_words_per_sentence=round(avg_wps, 2),
        avg_syllables_per_word=round(avg_spw, 2),
        target_min_grade=min_grade,
        target_max_grade=max_grade,
        in_target_range=in_range,
        readability_status=status,
        complex_words=complex_words,
        revision_guidance=guidance,
    )
