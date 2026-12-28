"""Static repository hygiene scanner preventing committed secrets and runtime files.

Checks all git-tracked (or workspace) source files for:
- Forbidden files (``.env``, ``*.tfvars``, ``*.tfstate``, private keys, SQLite DBs)
- Hardcoded API keys, OAuth tokens, or PEM private key blocks
- Accidental ``print()`` statements inside core ``math_mystery_agent`` modules
  (excluding the interactive ``cli.py`` entrypoint)
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

FORBIDDEN_FILENAMES = {".env", "terraform.tfvars", "terraform.tfstate"}
FORBIDDEN_SUFFIXES = {".pem", ".key", ".db", ".sqlite", ".sqlite3", ".tfstate"}

SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("google_oauth_token", re.compile(r"\bya29\.[0-9A-Za-z_-]{20,}\b")),
    ("github_token", re.compile(r"\b(?:ghp|gho|ghu|ghs|github_pat)_[0-9A-Za-z_]{20,}\b")),
    ("openai_style_key", re.compile(r"\bsk-[0-9A-Za-z_-]{24,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("private_key_block", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |)PRIVATE KEY-----")),
)

SKIP_FILES = {"uv.lock", "scripts/check_repo_hygiene.py", "terraform/.terraform.lock.hcl"}
PRINT_RE = re.compile(r"(?<!\w)print\s*\(")


def _list_candidate_files() -> list[Path]:
    result = subprocess.run(  # noqa: S603
        ["git", "ls-files", "--cached", "--others", "--exclude-standard"],  # noqa: S607
        cwd=REPO_ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    return [REPO_ROOT / line.strip() for line in result.stdout.splitlines() if line.strip()]


def main() -> int:
    violations: list[str] = []
    for path in _list_candidate_files():
        if not path.is_file():
            continue
        rel = path.relative_to(REPO_ROOT).as_posix()

        if path.name in FORBIDDEN_FILENAMES or path.suffix in FORBIDDEN_SUFFIXES:
            violations.append(f"{rel}: forbidden file type should not be committed")
            continue

        if rel == "uv.lock":
            lock_text = path.read_text(encoding="utf-8", errors="ignore")
            for match in re.finditer(r'(?:registry|url)\s*=\s*"([^"]+)"', lock_text):
                url = match.group(1)
                if not url.startswith(("https://pypi.org/", "https://files.pythonhosted.org/")):
                    violations.append(f"uv.lock: non-public package registry URL detected: {url}")
                    break
            continue

        if rel in SKIP_FILES:
            continue

        try:
            content = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue

        for label, pattern in SECRET_PATTERNS:
            if pattern.search(content):
                violations.append(f"{rel}: matched potential hardcoded secret ({label})")

        if (
            rel.startswith("math_mystery_agent/")
            and rel.endswith(".py")
            and rel != "math_mystery_agent/cli.py"
        ):
            for lineno, line in enumerate(content.splitlines(), start=1):
                stripped = line.strip()
                if stripped.startswith("#") or '"""' in stripped or "``print()``" in stripped:
                    continue
                if PRINT_RE.search(line):
                    violations.append(
                        f"{rel}:{lineno}: use structured JSON logger instead of print()"
                    )

    if violations:
        print("Hygiene check FAILED:")
        for item in violations:
            print(f"  - {item}")
        return 1

    print("Hygiene check PASSED: no secrets, forbidden files, or stray print() calls found.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
