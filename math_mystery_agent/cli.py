"""Interactive CLI for Starlight Clue Club with persistent sessions & HITL prompts.

Run with:
    uv run starlight-mystery
    uv run starlight-mystery --user-id player-1 --session-id showcase-1
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from dataclasses import dataclass
from typing import Any

from google.adk.flows.llm_flows.functions import REQUEST_CONFIRMATION_FUNCTION_CALL_NAME
from google.adk.runners import Runner
from google.genai import types

from math_mystery_agent.config import get_settings
from math_mystery_agent.memory.async_memory import get_memory_consolidator
from math_mystery_agent.observability.tracing import shutdown_tracing
from math_mystery_agent.runner import create_runner


@dataclass(frozen=True)
class _PendingConfirmation:
    call_id: str
    invocation_id: str
    tool_name: str
    tool_args: dict[str, Any]
    hint: str


def _parse_confirmation_call(
    fc: types.FunctionCall,
    invocation_id: str,
) -> _PendingConfirmation:
    args = dict(fc.args or {})
    orig = args.get("originalFunctionCall") or {}
    conf = args.get("toolConfirmation") or {}
    return _PendingConfirmation(
        call_id=str(fc.id or ""),
        invocation_id=invocation_id,
        tool_name=str(orig.get("name") or "high_stakes_action"),
        tool_args=dict(orig.get("args") or {}),
        hint=str(conf.get("hint") or "Please approve or reject this action."),
    )


async def _stream_turn(
    runner: Runner,
    *,
    user_id: str,
    session_id: str,
    message: types.Content,
    invocation_id: str | None = None,
) -> list[_PendingConfirmation]:
    pending: list[_PendingConfirmation] = []
    async for event in runner.run_async(
        user_id=user_id,
        session_id=session_id,
        invocation_id=invocation_id,
        new_message=message,
    ):
        if not event.content or not event.content.parts:
            continue
        for part in event.content.parts:
            if (
                part.function_call is not None
                and part.function_call.name == REQUEST_CONFIRMATION_FUNCTION_CALL_NAME
            ):
                pending.append(_parse_confirmation_call(part.function_call, event.invocation_id))
        if event.is_final_response():
            texts = [p.text.strip() for p in event.content.parts if p.text and p.text.strip()]
            if texts:
                print(f"\nDetective Pippa: {' '.join(texts)}\n")
    return pending


async def _run_interactive(user_id: str, session_id: str) -> int:
    cfg = get_settings()
    if not cfg.google_genai_use_vertexai and not os.getenv("GOOGLE_API_KEY"):
        print(
            "Missing GOOGLE_API_KEY (or GEMINI_API_KEY).\n"
            "Copy .env.example to .env and add your Google AI Studio key, "
            "or set GOOGLE_GENAI_USE_VERTEXAI=true with Vertex AI ADC."
        )
        return 1

    runner = create_runner(settings=cfg)
    print("============================================================")
    print("  Starlight Clue Club: The Case of the Missing Encore Trophy")
    print(f"  Session: {session_id}  |  User: {user_id}")
    print("  Type 'quit' or 'exit' to save and leave.")
    print("  Tip: Start with 'Start a Grade 7 mystery! I love K-pop.'")
    print("============================================================\n")

    try:
        while True:
            try:
                user_text = (await asyncio.to_thread(input, "You: ")).strip()
            except (EOFError, KeyboardInterrupt):
                print("\nSaving your case notebook. See you next time, detective!")
                break

            if not user_text:
                continue
            if user_text.lower() in {"quit", "exit"}:
                print("Saving your case notebook. See you next time, detective!")
                break

            msg = types.Content(role="user", parts=[types.Part.from_text(text=user_text)])
            pending = await _stream_turn(
                runner,
                user_id=user_id,
                session_id=session_id,
                message=msg,
            )

            while pending:
                req = pending.pop(0)
                print("\n[HUMAN CONFIRMATION REQUIRED]")
                print(f"  Action: {req.tool_name}")
                print(f"  Args:   {json.dumps(req.tool_args)}")
                print(f"  Note:   {req.hint}")
                answer = (
                    (await asyncio.to_thread(input, "Approve this action? [y/N]: ")).strip().lower()
                )
                approved = answer in {"y", "yes"}
                response_msg = types.Content(
                    role="user",
                    parts=[
                        types.Part(
                            function_response=types.FunctionResponse(
                                id=req.call_id,
                                name=REQUEST_CONFIRMATION_FUNCTION_CALL_NAME,
                                response={"confirmed": approved},
                            )
                        )
                    ],
                )
                more = await _stream_turn(
                    runner,
                    user_id=user_id,
                    session_id=session_id,
                    message=response_msg,
                    invocation_id=req.invocation_id,
                )
                pending.extend(more)
    finally:
        await get_memory_consolidator().drain(timeout=5.0)
        await runner.close()
        shutdown_tracing()
    return 0


def main() -> None:
    """CLI entrypoint for ``starlight-mystery``."""
    parser = argparse.ArgumentParser(
        description="Play Starlight Clue Club — an interactive ADK math mystery game."
    )
    parser.add_argument("--user-id", default="detective-1", help="Non-PII player identifier.")
    parser.add_argument(
        "--session-id",
        default="showcase-session-1",
        help="Persistent session ID (reuse to resume a saved mystery).",
    )
    args = parser.parse_args()
    raise SystemExit(asyncio.run(_run_interactive(args.user_id, args.session_id)))


if __name__ == "__main__":
    main()
