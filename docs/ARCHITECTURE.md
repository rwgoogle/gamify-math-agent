# Architecture & Design Decisions

## 1. Multi-Agent Orchestration

Rather than forcing one monolithic prompt to narrate, verify math, police readability, diagnose misconceptions, and synthesize deductions, **Starlight Clue Club** separates responsibilities across specialized ADK agents:

| Agent | ADK Pattern / Type | Model Tier | Default Model | Responsibility |
| --- | --- | --- | --- | --- |
| `starlight_mystery_coordinator` | `LlmAgent` (root coordinator) | `FAST` | `gemini-3.8-flash` | Manages game flow, grades answers via tools, delegates to specialists, and owns HITL-gated actions. |
| `clue_story_pipeline` | `SequentialAgent` (via `AgentTool`) | Workflow | — | Runs Architect → Readability Loop → Presenter as one clean tool call. |
| `mystery_puzzle_architect` | `LlmAgent` | `REASONING` | `gemini-3.1-pro-preview` | Fetches the verified chapter puzzle + lore and drafts a cozy, hobby-themed scene (`output_key="draft_scene"`). |
| `readability_refinement_loop` | `LoopAgent` (`max_iterations=3`) | Workflow | — | Iteratively checks and rewrites the draft until it lands in Flesch-Kincaid Grades 6.0–8.5. |
| `readability_critic_agent` | `LlmAgent` | `LITE` | `gemini-3.5-flash-lite` | Calls `evaluate_flesch_kincaid_readability`; calls `approve_readability_draft` (`actions.escalate = True`) when on target. |
| `narrative_polisher_agent` | `LlmAgent` | `FAST` | `gemini-3.8-flash` | Rewrites `draft_scene` using `readability_feedback` while preserving every math number verbatim. |
| `draft_scene_presenter` | `BaseAgent` (deterministic) | None | — | Emits the final approved `draft_scene` with zero extra LLM calls. |
| `math_tutor_agent` | `LlmAgent` (`sub_agent` transfer) | `REASONING` | `gemini-3.1-pro-preview` | Delivers Socratic, hobby-themed hints and diagnoses repeated misconceptions without spoiling answers. |
| `deduction_strategist` | `LlmAgent` (via `AgentTool`) | `REASONING` | `gemini-3.1-pro-preview` | Outputs a strictly validated `DeductionBriefOutput` JSON summary of unlocked evidence. |
| `LlmEventSummarizer` | ADK compaction summarizer | `LITE` | `gemini-3.5-flash-lite` | Compacts older session events into crisp, PII-free bullet summaries. |

### Dynamic Escalation & Free-Tier Fallback
`resolve_model_for_task()` in `math_mystery_agent/model_routing.py` also escalates `ANSWER_VERIFICATION` from `FAST` to `REASONING` when a student misses twice in a row (or once on Grade 8), setting `recommend_tutor_escalation=True` so the coordinator hands off to `math_tutor_agent`. Setting `AI_STUDIO_FREE_TIER=true` maps `REASONING` to `MODEL_FAST` for local prototyping on free-tier Google AI Studio keys while keeping `LITE` vs. `FAST` separation.

---

## 2. Anti-Spoiler, Server-Side Game State

`generate_chapter_math_clue` never returns `expected_answer`, `solution_steps`, or `culprit_id` to the LLM. Those fields remain inside `MysteryCaseStore` (SQLite with WAL mode). Only `verify_mystery_clue_answer` (deterministic comparison), `reveal_full_clue_solution` (HITL-gated), and `submit_final_suspect_accusation` (HITL-gated) read them.

Even if a player attempts a prompt injection, the model literally does not hold the secret answer or culprit in its context window. As defense-in-depth, `SafetyAndPolicyPlugin.after_model_callback` also masks explicit `"the answer is <expected>"` leaks against any active unsolved chapter.

---

## 3. Flesch-Kincaid Grade 6–8 Readability

`math_mystery_agent/readability.py` computes the standard Flesch-Kincaid Grade Level and Reading Ease offline with zero network calls:

- Strips Markdown formatting and normalizes coordinate pairs (e.g., `(3, -2)`) and decimals so math notation does not break sentence splitting.
- Uses standard English syllable heuristics plus curated overrides for math and hobby vocabulary (`piano`, `choreography`, `ratio`, `coordinate`, `lightstick`, `photocard`, `metronome`, `freestyle`, etc.).
- Targets **6.0–8.5** by default (`FK_MIN_GRADE`, `FK_MAX_GRADE`).
- `approve_readability_draft` strictly rejects approval if the reported grade falls outside `[FK_MIN_GRADE, FK_MAX_GRADE]`, returning a guided `READABILITY_OUT_OF_RANGE` error.

---

## 4. Context, Memory & Async Consolidation

1. **Sessions:** `DatabaseSessionService` (SQLite via `aiosqlite` locally, Cloud SQL PostgreSQL via `asyncpg` in production) or `VertexAiSessionService`.
2. **Long-term memory:** `SqliteVectorMemoryService` (implements ADK `BaseMemoryService` with 256-dim L2-normalized hashed unigram/bigram embeddings and cosine-similarity search) or `VertexAiMemoryBankService`.
3. **Compaction & caching:** ADK `EventsCompactionConfig` (both `compaction_interval` and `token_threshold`) + optional `ContextCacheConfig` + a deterministic `compact_contents_sliding_window()` safeguard in `before_model_callback` that never separates a `function_response` from its preceding `function_call`.
4. **Async writes:** `AsyncMemoryConsolidator` snapshots the session synchronously, spawns a tracked `asyncio.Task` guarded by an `asyncio.Semaphore`, offloads PII scrubbing/SQLite I/O via `asyncio.to_thread`, links the background OpenTelemetry span back to the triggering turn via `trace.Link`, and drains cleanly on `Runner.close()`.

---

## 5. Human-in-the-Loop (HITL) Flow

Three high-stakes tools—`reveal_full_clue_solution`, `submit_final_suspect_accusation`, and `reset_mystery_case_progress`—combine:
1. `FunctionTool(..., require_confirmation=True)` (emits `adk_request_confirmation` and pauses execution).
2. In-function `tool_context.tool_confirmation` / `tool_context.request_confirmation()` checks (defense-in-depth).
3. `ResumabilityConfig(is_resumable=True)` on `App` so paused invocations resume cleanly in both `adk web` and `starlight-mystery` CLI.
4. `SafetyAndPolicyPlugin.before_tool_callback` rejecting spoofed override keys such as `skip_confirmation`, `bypass_hitl`, or `confirmed`.

---

## 6. Observability & PII Redaction

- **Plugin order:** `SafetyAndPolicyPlugin` → `IntentOutcomeObservabilityPlugin` → `ReflectAndRetryToolPlugin` → `AsyncMemoryPlugin`.
- **Structured JSON logs:** `structlog` writes single-line JSON to `stderr` with `timestamp`, `severity`, `service`, `version`, `environment`, `trace_id`, `span_id`, and `logging.googleapis.com/*` fields.
- **Intent vs. outcome:** Every invocation, agent, and tool emits a `*_intent` event before execution and a matching `*_outcome` event (sharing `correlation_id`) after execution, distinguishing `success`, `pending_confirmation`, `cancelled_by_human`, `error`, and `exception`.
- **PII scrubbing:** `PiiRedactor` runs the deterministic local pass first (so raw API keys never leave the process), followed optionally by Google Cloud Sensitive Data Protection (Cloud DLP `deidentify_content`). It protects incoming user messages, `structlog` log records, and persistent memory writes.
