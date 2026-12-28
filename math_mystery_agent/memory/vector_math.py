"""Lightweight, deterministic text vectorization for persistent local vector search.

Produces L2-normalized hashed term-frequency + bigram vectors (256 dimensions)
stored as JSON arrays in SQLite so both the mystery lore knowledge base and the
local ``SqliteVectorMemoryService`` perform real cosine-similarity vector
retrieval offline with zero external API keys or heavy model downloads.
"""

from __future__ import annotations

import hashlib
import math
import re

VECTOR_DIM = 256
_TOKEN_RE = re.compile(r"[a-z0-9]+")
_STOP_WORDS: frozenset[str] = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "in",
        "is",
        "it",
        "of",
        "on",
        "or",
        "that",
        "the",
        "this",
        "to",
        "was",
        "with",
        "you",
        "your",
    }
)


def _tokenize(text: str) -> list[str]:
    tokens = [t for t in _TOKEN_RE.findall(text.lower()) if t not in _STOP_WORDS and len(t) > 1]
    bigrams = [f"{tokens[i]}_{tokens[i + 1]}" for i in range(len(tokens) - 1)]
    return tokens + bigrams


def _bucket_index(term: str, dim: int = VECTOR_DIM) -> tuple[int, float]:
    digest = hashlib.blake2b(term.encode("utf-8"), digest_size=8).digest()
    raw = int.from_bytes(digest, "big")
    idx = raw % dim
    sign = 1.0 if (raw >> 63) == 0 else -1.0
    return idx, sign


def embed_text(text: str, *, dim: int = VECTOR_DIM) -> list[float]:
    """Compute a deterministic, L2-normalized sparse-hashed embedding vector."""
    vec = [0.0] * dim
    terms = _tokenize(text)
    if not terms:
        return vec
    for term in terms:
        idx, sign = _bucket_index(term, dim=dim)
        weight = 0.6 if "_" in term else 1.0
        vec[idx] += sign * weight
    norm = math.sqrt(sum(v * v for v in vec))
    if norm > 0.0:
        vec = [round(v / norm, 6) for v in vec]
    return vec


def cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    """Compute cosine similarity clamped to ``[0.0, 1.0]`` for ranking."""
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b, strict=True))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return round(max(0.0, min(1.0, dot / (norm_a * norm_b))), 4)
