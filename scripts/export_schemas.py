"""Export strict JSON Schema (Draft 2020-12) definitions for all 14 ADK tools."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from math_mystery_agent.schemas import export_tool_json_schemas


def main() -> None:
    parser = argparse.ArgumentParser(description="Export ADK tool JSON schemas.")
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Optional file path to write JSON output (defaults to stdout).",
    )
    args = parser.parse_args()
    payload = json.dumps(export_tool_json_schemas(), indent=2, sort_keys=True)
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(payload + "\n", encoding="utf-8")
    else:
        print(payload)


if __name__ == "__main__":
    main()
