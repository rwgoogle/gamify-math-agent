# Starlight Clue Club (`gamify-math-agent`)

> **Track:** Agents for Good (Education) · **Framework:** Google Agent Development Kit (ADK-Python 2.x) · **Target Audience:** Middle School (Grades 6–8)

**Starlight Clue Club** is a stateful, multi-agent interactive mystery game that turns middle-school math—**fractions, ratios, percentages, algebra, and coordinate geometry**—into clues to solve *The Case of the Missing Encore Trophy*.

Every story scene, hint, and explanation is adapted to a **Flesch-Kincaid Grade Level of 6.0–8.5 (Grades 6–8)** using an automated self-evaluation loop and relatable analogies drawn from **current pop music, K-pop, ice skating, piano, and swimming**.

> **Note:** All characters, venues, music groups (*VELVET NOVA*, *Luna Ray*), and datasets are 100% original and synthetic.

---

## Problem & Solution

- **Problem:** Middle-school math drills often feel repetitive and disconnected from students' everyday interests. Meanwhile, general-purpose chatbots frequently hallucinate arithmetic, give away answers too quickly, drift into college-level reading complexity, forget progress across turns, and lack youth-safe privacy guardrails.
- **Solution:** A production-grade, multi-agent ADK system where:
  1. **Math is verified deterministically** (exact rational arithmetic via `fractions.Fraction` and a safe AST evaluator—never `eval()` and never LLM mental math).
  2. **Answers and the culprit stay server-side** in a persistent database, preventing accidental spoilers and prompt-injection leaks.
  3. **A `SequentialAgent` + `LoopAgent` pipeline** drafts and refines every mystery scene against a deterministic Flesch-Kincaid Grade 6–8 scorer before the player sees it.
  4. **Every replay is fresh:** choose Grade **6, 7, or 8** difficulty, with seeded/randomized numbers and a newly shuffled culprit across 5 linked chapters.
  5. **Full AgentOps discipline** underpins the game: 3-tier Gemini model routing, persistent sessions & vector memory, async background memory consolidation, context compaction, HITL confirmation hooks, guardrails (with optional Google Cloud Model Armor), structured JSON logging, intent-vs-outcome capture, OpenTelemetry tracing, PII redaction (with optional Cloud DLP), golden-dataset evals, Terraform IaC, and Secret Manager injection.

---

## The 5-Chapter Mystery

Right before Starlight Academy's Winter Showcase finale, the **Crystal Encore Trophy** vanishes from the backstage green room. Five fictional club captains are on the suspect board (**Sora Takahashi**, **Mina Park**, **Zoe Brooks**, **Maya Rivera**, and **Chloe Bennett**). Chapters 1–4 each clear one innocent friend; Chapter 5 pinpoints the trophy's exact `(x, y)` hiding spot and unlocks a wholesome finale.

| Chapter | Venue | Math Topic | Hobby Theme | Grade 6 → 7 → 8 Progression |
| :---: | --- | --- | --- | --- |
| 1 | Piano Recital Hall | **Fractions** | Piano | Unlike-denominator subtraction → multiplying fractions → multi-step remaining fraction |
| 2 | K-Pop Dance Studio (*VELVET NOVA*) | **Ratios** | K-pop | Simplifying ratios → part-to-whole + bonus update → two-sided changing ratio |
| 3 | Campus Radio Booth | **Percentages** | Current pop music | Percent of a whole → percent discount → reverse percentage (original price) |
| 4 | Starlight Aquatics Center | **Algebra** | Swimming | Two-step linear equation → distributive property → variables on both sides |
| 5 | Crystal Ice Skating Rink | **Coordinate Geometry** | Ice skating | 4-quadrant translation → axis reflection + translation → midpoint + reflection |

Players can also save a favorite hobby theme (`piano`, `kpop`, `pop_music`, `swimming`, or `ice_skating`) so hints on *any* chapter adapt to their favorite interest.

---

## Architecture Overview

```mermaid
flowchart TD
    User([Player: ADK Web UI / CLI]) --> App["ADK App (math_mystery_agent)<br/>ResumabilityConfig + EventsCompactionConfig + ContextCacheConfig"]

    subgraph Plugins["ADK Plugin Pipeline"]
        P1["SafetyAndPolicyPlugin<br/>(PII scrub, injection/youth-safety, Model Armor,<br/>sliding-window compaction, spoiler & FKGL self-eval)"]
        P2["IntentOutcomeObservabilityPlugin<br/>(structlog JSON intent/outcome + OpenTelemetry spans)"]
        P3["ReflectAndRetryToolPlugin<br/>(bounded tool-error self-correction)"]
        P4["AsyncMemoryPlugin<br/>(non-blocking post-turn consolidation)"]
    end

    App --> Plugins --> Coord["starlight_mystery_coordinator<br/>LlmAgent · FAST (gemini-3.8-flash)"]

    Coord -->|AgentTool| Seq["clue_story_pipeline (SequentialAgent)"]
    subgraph SeqBox["Clue & Readability Pipeline"]
        Arch["mystery_puzzle_architect<br/>REASONING (gemini-3.1-pro-preview)"]
        Loop["readability_refinement_loop (LoopAgent, max 3)"]
        Critic["readability_critic_agent<br/>LITE (gemini-3.5-flash-lite)"]
        Polish["narrative_polisher_agent<br/>FAST (gemini-3.8-flash)"]
        Pres["draft_scene_presenter<br/>(deterministic BaseAgent)"]
        Arch --> Loop
        Loop --> Critic
        Critic -->|FK outside 6.0-8.5| Polish --> Critic
        Critic -->|approve_readability_draft| Pres
    end
    Seq --> Arch

    Coord -->|sub_agent transfer| Tutor["math_tutor_agent<br/>REASONING (gemini-3.1-pro-preview)"]
    Coord -->|AgentTool| Deduct["deduction_strategist<br/>REASONING · output_schema=DeductionBriefOutput"]
    Coord -->|HITL require_confirmation=True| HITL["reveal_full_clue_solution<br/>submit_final_suspect_accusation<br/>reset_mystery_case_progress"]

    Coord --> Stores[("Persistent Stores<br/>DatabaseSessionService (SQLite / Cloud SQL) or VertexAiSessionService<br/>MysteryCaseStore (server-side answers + vector lore KB)<br/>SqliteVectorMemoryService or VertexAiMemoryBankService")]
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for deep-dive details and [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) for cloud deployment.

---

## Quick Start (Local with Google AI Studio)

### Prerequisites
- Python **3.11+**
- [`uv`](https://docs.astral.sh/uv/) (recommended)
- A [Google AI Studio](https://aistudio.google.com/) API key (or a Google Cloud project with Vertex AI enabled)

### 1. Clone and install
```bash
git clone https://github.com/rwgoogle/gamify-math-agent.git
cd gamify-math-agent
uv sync --extra dev
```
*(To also install optional Google Cloud and live ADK evaluation packages: `uv sync --all-extras`.)*

### 2. Configure your local `.env` (never committed)
```bash
cp .env.example .env
```
Edit `.env` and set your `GOOGLE_API_KEY`. If your Google AI Studio key is on the **free tier** (where `gemini-3.1-pro-preview` may require billing), also set:
```dotenv
AI_STUDIO_FREE_TIER=true
```
This keeps `LITE` on `gemini-3.5-flash-lite` and routes `REASONING` cleanly to `gemini-3.8-flash` for local testing.

### 3. Play in the ADK Web UI (with persistent SQLite sessions)
```bash
mkdir -p data
uv run adk web --port 8000 --session_service_uri sqlite+aiosqlite:///./data/starlight_sessions.db .
```
Open `http://127.0.0.1:8000`, pick `math_mystery_agent`, and try:
- `"Start a Grade 7 mystery! Call me Detective Nova and I love K-pop and ice skating."`
- `"Can I get a hint using a piano analogy?"`
- `"Show my detective notebook."`
- `"Reveal the full solution for this chapter."` *(triggers the interactive HITL Approve/Reject prompt!)*

### 4. Or play in the interactive CLI (with HITL confirmation prompts)
```bash
uv run starlight-mystery --user-id detective-1 --session-id showcase-1
```
Reuse the same `--session-id` later to resume your saved mystery right where you left off.

---

## Google Agents CLI (`google-agents-cli`) & ADK CLI Usage

This repository supports both the unified **Google Agents CLI** (`agents-cli`) and the **ADK CLI** (`adk`):

```bash
# Install / inspect Google Agents CLI
uv tool install google-agents-cli
agents-cli login                     # Authenticate with Google Cloud or AI Studio
agents-cli playground                # Launch the local interactive playground
agents-cli run "Start a Grade 6 mystery! I love swimming."
agents-cli eval run                  # Run agent inference and grade evaluation traces

# Provision infrastructure or deploy to Agent Runtime with Secret Manager injection
agents-cli infra single-project
agents-cli deploy \
  --deployment-target agent_runtime \
  --project YOUR_GCP_PROJECT_ID \
  --region us-central1 \
  --framework google-adk \
  --env-vars "GOOGLE_GENAI_USE_VERTEXAI=true,GOOGLE_CLOUD_LOCATION=global,SECRET_BACKEND=secret_manager,OTEL_EXPORTER=gcp" \
  --secrets "DATABASE_URL=starlight-math-dev-database-url:latest"

# Or deploy directly with the ADK CLI to Vertex AI Agent Engine
uv run adk deploy agent_engine \
  --project YOUR_GCP_PROJECT_ID \
  --region us-central1 \
  --display_name starlight-math-dev \
  --service_account starlight-math-dev-sa@YOUR_GCP_PROJECT_ID.iam.gserviceaccount.com \
  --agent_engine_config_file deployment/agent_engine_config.json \
  --otel_to_cloud \
  --update_if_exists \
  math_mystery_agent
```

Full Terraform, Secret Manager, and CI/CD instructions live in [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

---

## Testing, Automated Evaluations & Quality Checks

```bash
# Offline unit & integration tests (no API key required)
uv run pytest -m "not live" --cov=math_mystery_agent --cov-report=term-missing

# Offline golden-dataset regression suite (90+ checks across 8 categories)
uv run starlight-eval --min-pass-rate 1.0 --output eval_results/latest.json

# Live ADK trajectory & response evaluation (requires GOOGLE_API_KEY or Vertex AI)
uv run adk eval math_mystery_agent evals/starlight_mystery.evalset.json \
  --config_file_path evals/test_config.json \
  --print_detailed_results

# Lint, format, typecheck, secret/hygiene scan, and Terraform validation
make check
```

Export all 14 strict Draft 2020-12 tool JSON schemas at any time:
```bash
uv run python scripts/export_schemas.py --output /tmp/tool_schemas.json
```

---

## AgentOps Code Review Matrix (19 Criteria · 95 Points)

| Category | Criterion | Implementation Evidence |
| --- | --- | --- |
| **1. Tool & Interface Design** | Comprehensive Tool Docstrings | Google-style docstrings (purpose, when to call, every `Args:` field, `Returns:`, error behavior) on all 14 tools in `math_mystery_agent/tools/`; enforced by `tests/test_tools_and_hitl.py`. |
| | Descriptive Naming | Specific verb-noun names such as `start_new_mystery_case`, `verify_mystery_clue_answer`, `request_scaffolded_math_hint`, `evaluate_flesch_kincaid_readability`, `submit_final_suspect_accusation`, `reset_mystery_case_progress`. |
| | Explicit JSON Schemas | Strict Pydantic v2 `StrictSchema` (`extra="forbid"`) input/output models for all 14 tools, `export_tool_json_schemas()` (Draft 2020-12), `scripts/export_schemas.py`, and `output_schema=DeductionBriefOutput` on `deduction_strategist` (`math_mystery_agent/schemas.py`). |
| | Guided Error Handling | Every tool returns `ToolErrorResponse` (`status="error"`, `error_code`, `message`, `recovery_instruction`, `suggested_next_tool`, `retryable`) instead of raising unhandled exceptions. |
| **2. Context & Memory** | Robust System Instructions | Explicit 7-section `STARLIGHT_CONSTITUTION` plus role-specific instructions covering persona, 5 math topics, FK 6–8, analogies, anti-spoiler rules, youth safety/privacy, HITL, and error recovery (`math_mystery_agent/prompts.py`). |
| | History Compaction | ADK `EventsCompactionConfig` (interval + `token_threshold`) with `LlmEventSummarizer` on the LITE model, optional `ContextCacheConfig`, and deterministic `compact_contents_sliding_window` preserving function-call/response pairs (`math_mystery_agent/memory/compaction.py`). |
| | Persistent Session State | `DatabaseSessionService` (SQLite locally / Cloud SQL PostgreSQL in prod) or `VertexAiSessionService`; `SqliteVectorMemoryService` (cosine-similarity vectors) or `VertexAiMemoryBankService`; `MysteryCaseStore` SQLite DB + vector-indexed lore KB (`math_mystery_agent/memory/`). |
| | Async Memory Operations | `AsyncMemoryConsolidator` (`asyncio.create_task`, bounded `Semaphore`, `asyncio.to_thread`, error isolation, `drain()`) triggered post-turn by `AsyncMemoryPlugin` without blocking the UI (`math_mystery_agent/memory/async_memory.py`, `math_mystery_agent/plugins/memory_plugin.py`). |
| **3. Orchestration & Logic** | Multi-Agent Patterns | ADK Coordinator (`starlight_mystery_coordinator`) + `sub_agents` delegation (`math_tutor_agent`) + `SequentialAgent` (`clue_story_pipeline`) + `LoopAgent` (`readability_refinement_loop`) + deterministic `BaseAgent` (`DraftScenePresenterAgent`) + `AgentTool` (`deduction_strategist`). |
| | Strategic Model Routing | 3-tier router (`LITE`: `gemini-3.5-flash-lite`, `FAST`: `gemini-3.8-flash`, `REASONING`: `gemini-3.1-pro-preview`) with dynamic escalation on repeated misses / Grade 8 and optional `AI_STUDIO_FREE_TIER` fallback (`math_mystery_agent/model_routing.py`). |
| | Guardrails & Policy Plugins | `SafetyAndPolicyPlugin` (prompt-injection, youth safety, optional Google Cloud Model Armor, tool-arg/bypass policy, spoiler masking, FKGL self-eval), ADK `ReflectAndRetryToolPlugin`, `LoopAgent` readability self-eval, and strict Gemini `SafetySetting`s (`math_mystery_agent/plugins/guardrails.py`). |
| | Human-in-the-Loop Hooks | `FunctionTool(..., require_confirmation=True)` + explicit `tool_context.request_confirmation()` + `ResumabilityConfig(is_resumable=True)` on `reveal_full_clue_solution`, `submit_final_suspect_accusation`, and `reset_mystery_case_progress` (`math_mystery_agent/tools/hitl_tools.py`, `math_mystery_agent/cli.py`). |
| **4. Observability & Tracing** | Structured JSON Logging | `structlog` JSON renderer with ISO-8601 UTC timestamps, Cloud Logging `severity`, service metadata, and `trace_id`/`span_id` correlation; zero `print()` in core modules, enforced by Ruff `T20` (`math_mystery_agent/observability/logging_config.py`). |
| | Intent vs. Outcome Capture | `IntentOutcomeObservabilityPlugin` emits paired `invocation_intent`/`outcome`, `agent_intent`/`outcome`, and `tool_intent`/`outcome` (with `correlation_id`, `intended_action`, `actual_status`, `intent_fulfilled`, `duration_ms`) (`math_mystery_agent/plugins/observability.py`). |
| | Distributed Tracing | OpenTelemetry `TracerProvider` supporting Google Cloud Trace, OTLP HTTP, console, and in-memory exporters, linking nested spans from invocation → agent → tool → DB/guardrail and linked async memory spans (`math_mystery_agent/observability/tracing.py`). |
| | PII Redaction | `PiiRedactor` combining Google Cloud Sensitive Data Protection (Cloud DLP `deidentify_content`) with an always-on local scrubber across incoming messages, `structlog` logs, and persistent memory before storage (`math_mystery_agent/observability/pii_redaction.py`). |
| **5. Infrastructure & CI/CD** | Automated Evaluation Suites | Offline golden-dataset harness (`evals/golden_dataset.json`, `evals/run_golden_eval.py`), live ADK `EvalSet` (`evals/starlight_mystery.evalset.json`, `evals/test_config.json`), `pytest` suite (`tests/`), and GitHub Actions CI/CD (`.github/workflows/ci.yml`, `deploy.yml`). |
| | Infrastructure as Code | Validated Terraform (`terraform/`: APIs, least-privilege IAM, Secret Manager, GCS, Artifact Registry, Cloud SQL PostgreSQL, Cloud DLP template, Model Armor template, `google_vertex_ai_reasoning_engine`, Cloud Logging metric), `Dockerfile`, plus `agents-cli` & `adk` CLI docs (`docs/DEPLOYMENT.md`). |
| | Secure Secret Management | Zero hardcoded keys; `SecretProvider` fetches from Google Cloud Secret Manager with caching and `SecretStr` wrapping, falling back to env vars / gitignored `.env` locally (`math_mystery_agent/secrets.py`), plus `scripts/check_repo_hygiene.py` and WIF in CI/CD. |

---

## Repository Layout

```text
gamify-math-agent/
├── math_mystery_agent/          # ADK agent package (discovered by `adk web` / `adk eval`)
│   ├── agent.py                 # Root coordinator + ADK `App` entrypoint
│   ├── sub_agents.py            # SequentialAgent, LoopAgent, tutor, deduction strategist
│   ├── prompts.py               # STARLIGHT_CONSTITUTION & role instructions
│   ├── config.py                # Typed Pydantic settings
│   ├── secrets.py               # Google Cloud Secret Manager + env fallback
│   ├── model_routing.py         # 3-tier Gemini model router (Lite / Fast / Reasoning)
│   ├── readability.py           # Deterministic Flesch-Kincaid Grade 6-8 scorer
│   ├── schemas.py               # Strict Pydantic v2 I/O schemas & JSON Schema export
│   ├── runner.py                # Persistent ADK Runner factory
│   ├── cli.py                   # Interactive CLI with HITL pause/resume
│   ├── game/                    # Math engine, 5-chapter puzzle generator, story data
│   ├── memory/                  # Case store, vector memory, compaction, async consolidator
│   ├── observability/           # PII redaction (Cloud DLP + local), OTel tracing, structlog
│   ├── plugins/                 # Guardrails, intent/outcome observability, async memory
│   └── tools/                   # 14 ADK tools (gameplay, utility, HITL-gated)
├── evals/                       # Golden dataset, offline runner, ADK evalset & test_config
├── tests/                       # Pytest unit, integration, and live eval tests
├── terraform/                   # Google Cloud IaC (Agent Engine, Cloud SQL, DLP, Model Armor, IAM)
├── deployment/                  # Agent Engine runtime config
├── scripts/                     # Repo hygiene scanner & JSON schema exporter
├── docs/                        # ARCHITECTURE.md & DEPLOYMENT.md
├── .github/workflows/           # Automated CI and WIF-based CD workflows
├── Dockerfile
├── Makefile
├── pyproject.toml
└── .env.example
```

## License

Licensed under the [Apache License 2.0](LICENSE).
