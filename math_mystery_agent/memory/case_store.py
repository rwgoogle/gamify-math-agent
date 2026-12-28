"""Persistent SQLite store for mystery case state and the vector-indexed lore KB.

Keeping ``expected_answer``, ``solution_steps``, and ``culprit_id`` inside this
server-side database (rather than returning them to the LLM in tool outputs)
prevents accidental spoilers and blocks prompt-injection attempts from reading
unsolved answers out of the prompt context.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from math_mystery_agent.config import get_settings
from math_mystery_agent.game.puzzle_generator import ChapterPuzzle, MysteryCaseBlueprint
from math_mystery_agent.game.story_data import LORE_AND_MATH_GUIDE_DOCS
from math_mystery_agent.memory.vector_math import cosine_similarity, embed_text
from math_mystery_agent.observability.tracing import get_tracer
from math_mystery_agent.schemas import AnalogyTheme, LoreEntry, MathTopic

CaseStatus = Literal["active", "solved", "closed_unsolved"]


@dataclass
class ChapterProgress:
    """Mutable per-chapter tracking inside a persisted mystery case."""

    attempts: int = 0
    failed_attempts: int = 0
    hints_used: int = 0
    solved: bool = False
    revealed: bool = False
    points_awarded: int = 0
    last_misconception: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "attempts": self.attempts,
            "failed_attempts": self.failed_attempts,
            "hints_used": self.hints_used,
            "solved": self.solved,
            "revealed": self.revealed,
            "points_awarded": self.points_awarded,
            "last_misconception": self.last_misconception,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ChapterProgress:
        return cls(
            attempts=int(data.get("attempts", 0)),
            failed_attempts=int(data.get("failed_attempts", 0)),
            hints_used=int(data.get("hints_used", 0)),
            solved=bool(data.get("solved", False)),
            revealed=bool(data.get("revealed", False)),
            points_awarded=int(data.get("points_awarded", 0)),
            last_misconception=data.get("last_misconception"),
        )


@dataclass
class MysteryCaseRecord:
    """Full persisted record for a player's mystery case."""

    case_id: str
    user_id: str
    session_id: str
    case_title: str
    detective_nickname: str
    seed: int
    grade_level: int
    favorite_theme: AnalogyTheme
    culprit_id: str
    trophy_location: str
    case_status: CaseStatus
    current_chapter: int
    total_score: int
    streak: int
    chapters: dict[int, ChapterPuzzle]
    progress: dict[int, ChapterProgress] = field(default_factory=dict)
    unlocked_clues: list[str] = field(default_factory=list)
    cleared_suspect_ids: list[str] = field(default_factory=list)
    accused_suspect_id: str | None = None
    updated_at: str = ""

    @classmethod
    def from_blueprint(
        cls,
        blueprint: MysteryCaseBlueprint,
        *,
        user_id: str,
        session_id: str,
        detective_nickname: str,
        favorite_theme: AnalogyTheme,
    ) -> MysteryCaseRecord:
        now = datetime.now(UTC).isoformat()
        return cls(
            case_id=blueprint.case_id,
            user_id=user_id,
            session_id=session_id,
            case_title=blueprint.case_title,
            detective_nickname=detective_nickname,
            seed=blueprint.seed,
            grade_level=blueprint.grade_level,
            favorite_theme=favorite_theme,
            culprit_id=blueprint.culprit_id,
            trophy_location=blueprint.trophy_location,
            case_status="active",
            current_chapter=1,
            total_score=0,
            streak=0,
            chapters={ch.chapter_number: ch for ch in blueprint.chapters},
            progress={ch.chapter_number: ChapterProgress() for ch in blueprint.chapters},
            updated_at=now,
        )

    def solved_chapters(self) -> list[int]:
        return sorted(num for num, prog in self.progress.items() if prog.solved)

    def next_unsolved_chapter(self) -> int | None:
        for num in range(1, 6):
            if not self.progress[num].solved:
                return num
        return None

    def to_json(self) -> str:
        payload = {
            "case_id": self.case_id,
            "user_id": self.user_id,
            "session_id": self.session_id,
            "case_title": self.case_title,
            "detective_nickname": self.detective_nickname,
            "seed": self.seed,
            "grade_level": self.grade_level,
            "favorite_theme": self.favorite_theme,
            "culprit_id": self.culprit_id,
            "trophy_location": self.trophy_location,
            "case_status": self.case_status,
            "current_chapter": self.current_chapter,
            "total_score": self.total_score,
            "streak": self.streak,
            "chapters": {str(k): v.to_dict() for k, v in self.chapters.items()},
            "progress": {str(k): v.to_dict() for k, v in self.progress.items()},
            "unlocked_clues": self.unlocked_clues,
            "cleared_suspect_ids": self.cleared_suspect_ids,
            "accused_suspect_id": self.accused_suspect_id,
            "updated_at": self.updated_at,
        }
        return json.dumps(payload)

    @classmethod
    def from_json(cls, raw: str) -> MysteryCaseRecord:
        data = json.loads(raw)
        return cls(
            case_id=str(data["case_id"]),
            user_id=str(data["user_id"]),
            session_id=str(data["session_id"]),
            case_title=str(data["case_title"]),
            detective_nickname=str(data["detective_nickname"]),
            seed=int(data["seed"]),
            grade_level=int(data["grade_level"]),
            favorite_theme=data["favorite_theme"],
            culprit_id=str(data["culprit_id"]),
            trophy_location=str(data["trophy_location"]),
            case_status=data["case_status"],
            current_chapter=int(data["current_chapter"]),
            total_score=int(data["total_score"]),
            streak=int(data["streak"]),
            chapters={int(k): ChapterPuzzle.from_dict(v) for k, v in data["chapters"].items()},
            progress={int(k): ChapterProgress.from_dict(v) for k, v in data["progress"].items()},
            unlocked_clues=list(data.get("unlocked_clues", [])),
            cleared_suspect_ids=list(data.get("cleared_suspect_ids", [])),
            accused_suspect_id=data.get("accused_suspect_id"),
            updated_at=str(data.get("updated_at", "")),
        )


class MysteryCaseStore:
    """Thread-safe, persistent SQLite store for cases and vector-indexed lore."""

    def __init__(self, db_path: str) -> None:
        self._db_path = db_path
        self._lock = threading.Lock()
        if db_path != ":memory:":
            Path(db_path).expanduser().parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()
        self._seed_lore_documents()

    def _init_schema(self) -> None:
        with self._lock, self._conn:
            if self._db_path != ":memory:":
                self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS mystery_cases (
                    case_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    case_status TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )
            self._conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_mystery_cases_session
                ON mystery_cases (session_id, updated_at DESC);
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS lore_documents (
                    doc_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    topic TEXT NOT NULL,
                    theme TEXT NOT NULL,
                    content TEXT NOT NULL,
                    embedding_json TEXT NOT NULL
                );
                """
            )

    def _seed_lore_documents(self) -> None:
        with self._lock, self._conn:
            for doc in LORE_AND_MATH_GUIDE_DOCS:
                text_for_vec = f"{doc['title']} {doc['topic']} {doc['theme']} {doc['content']}"
                vec_json = json.dumps(embed_text(text_for_vec))
                self._conn.execute(
                    """
                    INSERT OR IGNORE INTO lore_documents
                        (doc_id, title, topic, theme, content, embedding_json)
                    VALUES (?, ?, ?, ?, ?, ?);
                    """,
                    (
                        doc["doc_id"],
                        doc["title"],
                        doc["topic"],
                        doc["theme"],
                        doc["content"],
                        vec_json,
                    ),
                )

    def save_case(self, record: MysteryCaseRecord) -> None:
        """Insert or update a ``MysteryCaseRecord`` atomically."""
        tracer = get_tracer()
        with tracer.start_as_current_span("mystery.db.save_case") as span:
            span.set_attribute("mystery.case_id", record.case_id)
            span.set_attribute("mystery.chapter", record.current_chapter)
            record.updated_at = datetime.now(UTC).isoformat()
            with self._lock, self._conn:
                self._conn.execute(
                    """
                    INSERT INTO mystery_cases
                        (case_id, user_id, session_id, case_status, payload_json, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(case_id) DO UPDATE SET
                        case_status = excluded.case_status,
                        payload_json = excluded.payload_json,
                        updated_at = excluded.updated_at;
                    """,
                    (
                        record.case_id,
                        record.user_id,
                        record.session_id,
                        record.case_status,
                        record.to_json(),
                        record.updated_at,
                    ),
                )

    def get_case(self, case_id: str) -> MysteryCaseRecord | None:
        """Fetch a persisted case by ``case_id``."""
        tracer = get_tracer()
        with tracer.start_as_current_span("mystery.db.get_case") as span:
            span.set_attribute("mystery.case_id", case_id)
            with self._lock:
                row = self._conn.execute(
                    "SELECT payload_json FROM mystery_cases WHERE case_id = ?;",
                    (case_id,),
                ).fetchone()
            return MysteryCaseRecord.from_json(row["payload_json"]) if row else None

    def get_latest_case_for_session(self, session_id: str) -> MysteryCaseRecord | None:
        """Fetch the most recently updated case bound to ``session_id``."""
        with self._lock:
            row = self._conn.execute(
                """
                SELECT payload_json FROM mystery_cases
                WHERE session_id = ?
                ORDER BY updated_at DESC
                LIMIT 1;
                """,
                (session_id,),
            ).fetchone()
        return MysteryCaseRecord.from_json(row["payload_json"]) if row else None

    def delete_case(self, case_id: str) -> bool:
        """Delete a persisted case record, returning True if a row was removed."""
        tracer = get_tracer()
        with tracer.start_as_current_span("mystery.db.delete_case") as span:
            span.set_attribute("mystery.case_id", case_id)
            with self._lock, self._conn:
                cursor = self._conn.execute(
                    "DELETE FROM mystery_cases WHERE case_id = ?;",
                    (case_id,),
                )
                return cursor.rowcount > 0

    def search_lore(
        self,
        query: str,
        *,
        topic_filter: MathTopic | None = None,
        theme_filter: AnalogyTheme | None = None,
        top_k: int = 3,
    ) -> list[LoreEntry]:
        """Rank persisted lore and math-guide docs by cosine similarity."""
        tracer = get_tracer()
        with tracer.start_as_current_span("mystery.db.search_lore") as span:
            span.set_attribute("mystery.top_k", top_k)
            with self._lock:
                rows = self._conn.execute(
                    """
                    SELECT doc_id, title, topic, theme, content, embedding_json
                    FROM lore_documents
                    WHERE (? IS NULL OR topic = ?)
                      AND (? IS NULL OR theme = ?);
                    """,
                    (topic_filter, topic_filter, theme_filter, theme_filter),
                ).fetchall()

            query_vec = embed_text(query)
            scored: list[LoreEntry] = []
            for row in rows:
                doc_vec: list[float] = json.loads(row["embedding_json"])
                score = cosine_similarity(query_vec, doc_vec)
                scored.append(
                    LoreEntry(
                        doc_id=str(row["doc_id"]),
                        title=str(row["title"]),
                        topic=row["topic"],
                        theme=row["theme"],
                        content=str(row["content"]),
                        similarity_score=score,
                        source_backend="sqlite_vector",
                    )
                )
            scored.sort(key=lambda entry: entry.similarity_score, reverse=True)
            return scored[:top_k]

    def close(self) -> None:
        """Close the underlying SQLite connection."""
        with self._lock:
            self._conn.close()


@lru_cache(maxsize=1)
def get_case_store() -> MysteryCaseStore:
    """Return the cached ``MysteryCaseStore`` configured from ``AgentSettings``."""
    cfg = get_settings()
    cfg.ensure_local_data_dirs()
    return MysteryCaseStore(cfg.case_store_path)


def reset_case_store_cache() -> None:
    """Clear the cached ``MysteryCaseStore`` singleton (primarily for tests)."""
    if get_case_store.cache_info().currsize > 0:
        get_case_store().close()
    get_case_store.cache_clear()
