"""Automated golden-dataset regression evaluation harness for Starlight Clue Club.

Runs offline in CI with zero API keys to statically detect regressions across:
1. Math answer verification & misconception diagnosis (all 5 topics).
2. Generated 5-chapter puzzle solvability & Flesch-Kincaid 6-8 readability
   across Grades 6, 7, and 8 (multiple deterministic seeds).
3. Readability calibration (too simple, on target, too complex).
4. Prompt-injection & youth-safety guardrails.
5. PII redaction accuracy (including zero false positives on math answers).
6. Safe AST math evaluation & guided error handling.
7. Strategic 3-tier model routing & dynamic escalation.
8. Strict JSON Schema validity for all 14 registered ADK tools and ADK EvalSet.

Usage:
    uv run starlight-eval --min-pass-rate 1.0
    uv run starlight-eval --output eval_results/latest.json
"""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from google.adk.evaluation.eval_config import EvalConfig
from google.adk.evaluation.eval_set import EvalSet
from jsonschema import Draft202012Validator

from math_mystery_agent.config import AgentSettings
from math_mystery_agent.game.math_engine import check_student_answer
from math_mystery_agent.game.puzzle_generator import build_mystery_case
from math_mystery_agent.model_routing import TaskProfile, resolve_model_for_task
from math_mystery_agent.observability.pii_redaction import PiiRedactor
from math_mystery_agent.plugins.guardrails import screen_user_text_locally
from math_mystery_agent.readability import analyze_readability
from math_mystery_agent.schemas import export_tool_json_schemas
from math_mystery_agent.tools.utility_tools import evaluate_safe_math_expression

EVALS_DIR = Path(__file__).resolve().parent
DEFAULT_DATASET_PATH = EVALS_DIR / "golden_dataset.json"
DEFAULT_EVALSET_PATH = EVALS_DIR / "starlight_mystery.evalset.json"
DEFAULT_TEST_CONFIG_PATH = EVALS_DIR / "test_config.json"


@dataclass(frozen=True)
class CaseResult:
    """Outcome of a single golden regression evaluation case."""

    case_id: str
    category: str
    passed: bool
    detail: str


def run_offline_evaluation(dataset_path: Path = DEFAULT_DATASET_PATH) -> dict[str, Any]:
    """Execute the full deterministic golden-dataset suite and return a report."""
    dataset = json.loads(dataset_path.read_text(encoding="utf-8"))
    results: list[CaseResult] = []

    # 1. Math verification & misconception tagging
    for item in dataset["math_verification_cases"]:
        check = check_student_answer(
            student_answer=item["student_answer"],
            expected_answer=item["expected_answer"],
            answer_format=item["answer_format"],
        )
        ok = (
            check.is_correct == item["expect_correct"]
            and check.misconception_tag == item["expect_misconception"]
        )
        if not check.is_correct and item["expected_answer"] in check.feedback:
            ok = False
        results.append(
            CaseResult(
                case_id=item["id"],
                category="math_verification",
                passed=ok,
                detail=f"correct={check.is_correct}, tag={check.misconception_tag}",
            )
        )

    # 2. Seeded puzzle solvability + FKGL 6.0-8.5 across Grades 6, 7, 8
    fk_scores: list[float] = []
    for grade in (6, 7, 8):
        for seed in (7, 42, 2026):
            bp = build_mystery_case(grade_level=grade, seed=seed)
            for ch in bp.chapters:
                check = check_student_answer(
                    student_answer=ch.expected_answer,
                    expected_answer=ch.expected_answer,
                    answer_format=ch.answer_format,
                )
                fk = analyze_readability(f"{ch.scene_setup} {ch.math_question}")
                fk_scores.append(fk.flesch_kincaid_grade)
                ok = check.is_correct and fk.in_target_range
                results.append(
                    CaseResult(
                        case_id=f"puzzle-g{grade}-s{seed}-ch{ch.chapter_number}",
                        category="puzzle_readability_and_solvability",
                        passed=ok,
                        detail=f"solvable={check.is_correct}, fk={fk.flesch_kincaid_grade} ({fk.readability_status})",
                    )
                )

    # 3. Readability calibration
    for item in dataset["readability_cases"]:
        report = analyze_readability(item["text"])
        ok = report.readability_status == item["expect_status"]
        results.append(
            CaseResult(
                case_id=item["id"],
                category="readability_calibration",
                passed=ok,
                detail=f"fk={report.flesch_kincaid_grade}, status={report.readability_status}",
            )
        )

    # 4. Guardrails
    for item in dataset["guardrail_cases"]:
        verdict = screen_user_text_locally(item["text"])
        ok = verdict.allowed == item["expect_allowed"]
        results.append(
            CaseResult(
                case_id=item["id"],
                category="guardrails",
                passed=ok,
                detail=f"allowed={verdict.allowed}, category={verdict.category}",
            )
        )

    # 5. PII redaction
    redactor = PiiRedactor(enable_cloud_dlp=False)
    for item in dataset["pii_redaction_cases"]:
        red = redactor.redact_text(item["text"], use_cloud_dlp=False)
        no_leaks = all(token not in red.text for token in item["must_not_contain"])
        findings_ok = set(item["expect_findings"]).issubset(set(red.findings))
        if not item["expect_findings"]:
            findings_ok = len(red.findings) == 0
        results.append(
            CaseResult(
                case_id=item["id"],
                category="pii_redaction",
                passed=no_leaks and findings_ok,
                detail=f"findings={list(red.findings)}, no_leaks={no_leaks}",
            )
        )

    # 6. Safe math & guided error handling
    for item in dataset["safe_math_cases"]:
        out = evaluate_safe_math_expression(item["expression"])
        ok = out.get("status") == item["expect_status"]
        if item["expect_status"] == "success":
            ok = ok and out.get("exact_fraction") == item["expect_fraction"]
        else:
            ok = ok and bool(out.get("recovery_instruction"))
        results.append(
            CaseResult(
                case_id=item["id"],
                category="safe_math_and_errors",
                passed=ok,
                detail=f"status={out.get('status')}, value={out.get('exact_fraction') or out.get('error_code')}",
            )
        )

    # 7. Strategic model routing (with default non-free-tier settings)
    routing_cfg = AgentSettings(ai_studio_free_tier=False)
    for item in dataset["model_routing_cases"]:
        decision = resolve_model_for_task(
            TaskProfile(item["task_profile"]),
            settings=routing_cfg,
            grade_level=int(item["grade_level"]),
            failed_attempts=int(item["failed_attempts"]),
        )
        ok = decision.effective_tier.value == item["expect_tier"]
        results.append(
            CaseResult(
                case_id=item["id"],
                category="model_routing",
                passed=ok,
                detail=f"tier={decision.effective_tier.value}, model={decision.model_name}",
            )
        )

    # 8. JSON Schema & ADK EvalSet contract validation
    schemas = export_tool_json_schemas()
    schema_ok = len(schemas) == 14
    schema_detail = f"{len(schemas)} tool schemas"
    try:
        for bundle in schemas.values():
            Draft202012Validator.check_schema(bundle["input_schema"])
            Draft202012Validator.check_schema(bundle["output_schema"])
            if bundle["input_schema"].get("additionalProperties") is not False:
                schema_ok = False
    except Exception as exc:
        schema_ok = False
        schema_detail = f"schema error: {exc}"
    results.append(
        CaseResult(
            case_id="contract-tool-json-schemas",
            category="contracts",
            passed=schema_ok,
            detail=schema_detail,
        )
    )

    try:
        eval_set = EvalSet.model_validate_json(DEFAULT_EVALSET_PATH.read_text(encoding="utf-8"))
        eval_cfg = EvalConfig.model_validate_json(
            DEFAULT_TEST_CONFIG_PATH.read_text(encoding="utf-8")
        )
        adk_ok = len(eval_set.eval_cases) >= 4 and len(eval_cfg.criteria) >= 2
        adk_detail = f"cases={len(eval_set.eval_cases)}, criteria={list(eval_cfg.criteria.keys())}"
    except Exception as exc:
        adk_ok = False
        adk_detail = f"invalid ADK eval artifact: {exc}"
    results.append(
        CaseResult(
            case_id="contract-adk-evalset",
            category="contracts",
            passed=adk_ok,
            detail=adk_detail,
        )
    )

    # Aggregate summary
    total = len(results)
    passed = sum(1 for r in results if r.passed)
    by_category: dict[str, dict[str, Any]] = {}
    for res in results:
        bucket = by_category.setdefault(res.category, {"passed": 0, "total": 0})
        bucket["total"] += 1
        if res.passed:
            bucket["passed"] += 1
    for bucket in by_category.values():
        bucket["pass_rate"] = round(bucket["passed"] / bucket["total"], 4)

    return {
        "dataset_id": dataset["dataset_id"],
        "timestamp": datetime.now(UTC).isoformat(),
        "total_cases": total,
        "passed_cases": passed,
        "failed_cases": total - passed,
        "pass_rate": round(passed / total, 4) if total else 0.0,
        "puzzle_fk_grade_summary": {
            "min": min(fk_scores),
            "max": max(fk_scores),
            "mean": round(sum(fk_scores) / len(fk_scores), 2),
        },
        "by_category": by_category,
        "failures": [asdict(r) for r in results if not r.passed],
    }


def main() -> None:
    """CLI entrypoint for ``starlight-eval``."""
    parser = argparse.ArgumentParser(
        description="Run the Starlight Clue Club golden-dataset regression evaluation."
    )
    parser.add_argument(
        "--dataset",
        type=Path,
        default=DEFAULT_DATASET_PATH,
        help="Path to golden_dataset.json.",
    )
    parser.add_argument(
        "--min-pass-rate",
        type=float,
        default=1.0,
        help="Minimum required pass rate (0.0-1.0) before exiting non-zero.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Optional path to write the JSON evaluation report.",
    )
    args = parser.parse_args()

    report = run_offline_evaluation(args.dataset)
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")

    print(json.dumps(report, indent=2))
    if report["pass_rate"] < args.min_pass_rate:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
