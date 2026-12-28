"""Active PII and secret scrubbing for logs, traces, and persistent memory.

Because Starlight Clue Club is designed for middle-school learners (Grades 6-8),
sensitive personal information and credentials are scrubbed *before* reaching
structured logs, OpenTelemetry span attributes, or long-term memory stores.

Two layers work together:
1. **Google Cloud Sensitive Data Protection (Cloud DLP API)** when
   ``ENABLE_CLOUD_DLP=true`` and ``GOOGLE_CLOUD_PROJECT`` is configured.
2. **Always-on deterministic local scrubber** covering emails, phone numbers,
   SSNs, credit cards, street addresses, dates of birth, student IDs, IPv4
   addresses, self-disclosed full names, and API keys/tokens (both as a fast
   offline fallback and as defense-in-depth alongside Cloud DLP).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from math_mystery_agent.config import get_settings

_SENSITIVE_KEY_NAMES: frozenset[str] = frozenset(
    {
        "api_key",
        "apikey",
        "authorization",
        "bearer_token",
        "client_secret",
        "credential",
        "credentials",
        "database_url",
        "db_password",
        "expected_answer",
        "gemini_api_key",
        "google_api_key",
        "password",
        "private_key",
        "secret",
        "secret_value",
        "ssn",
        "token",
    }
)

_CLOUD_DLP_INFO_TYPES: tuple[str, ...] = (
    "EMAIL_ADDRESS",
    "PHONE_NUMBER",
    "US_SOCIAL_SECURITY_NUMBER",
    "CREDIT_CARD_NUMBER",
    "STREET_ADDRESS",
    "DATE_OF_BIRTH",
    "IP_ADDRESS",
    "GCP_API_KEY",
)

# Ordered from most specific to broadest to prevent partial overlapping matches.
_LOCAL_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("API_KEY", re.compile(r"\bAIza[0-9A-Za-z_-]{30,45}\b")),
    ("API_KEY", re.compile(r"\bya29\.[0-9A-Za-z_-]{15,}\b")),
    ("API_KEY", re.compile(r"\b(?:ghp|gho|ghu|ghs|github_pat)_[0-9A-Za-z_]{20,}\b")),
    ("API_KEY", re.compile(r"\bsk-[0-9A-Za-z_-]{20,}\b")),
    ("AUTH_TOKEN", re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]{16,}\b", re.IGNORECASE)),
    (
        "EMAIL_ADDRESS",
        re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
    ),
    ("SSN", re.compile(r"\b(?!000|666|9\d\d)\d{3}[- ]\d{2}[- ]\d{4}\b")),
    (
        "CREDIT_CARD",
        re.compile(r"\b(?:\d{4}[- ]?){3}\d{4}\b"),
    ),
    (
        "DATE_OF_BIRTH",
        re.compile(
            r"\b(?:born on|birthday is|dob\s*[:=]|date of birth\s*(?:is|[:=]))\s*"
            r"(?:\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|"
            r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2},?\s+\d{4})",
            re.IGNORECASE,
        ),
    ),
    (
        "STUDENT_ID",
        re.compile(
            r"\bstudent\s*(?:id|number|#)\s*(?:is|[:=])?\s*[A-Za-z0-9-]{5,14}\b", re.IGNORECASE
        ),
    ),
    (
        "PHONE_NUMBER",
        re.compile(r"(?<!\w)(?:\+?1[-.\s]?)?(?:\(\d{3}\)|\d{3})[-.\s]\d{3}[-.\s]\d{4}(?!\w)"),
    ),
    (
        "STREET_ADDRESS",
        re.compile(
            r"\b\d{1,5}\s+(?:[A-Z][a-zA-Z0-9]*\s+){1,3}"
            r"(?:Street|St|Avenue|Ave|Road|Rd|Boulevard|Blvd|Lane|Ln|Drive|Dr|Court|Ct|Way)\b\.?"
        ),
    ),
    (
        "IP_ADDRESS",
        re.compile(r"\b(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)\b"),
    ),
    (
        "PERSON_NAME",
        re.compile(
            r"\b(?:my (?:real |full )?name is|i am legally)\s+([A-Z][a-z]+\s+[A-Z][a-z]+)\b"
        ),
    ),
)


@dataclass(frozen=True)
class RedactionResult:
    """Outcome of scrubbing a text payload for PII and credentials."""

    text: str
    redacted: bool
    findings: tuple[str, ...]
    backend_used: str


def _passes_luhn(digits: str) -> bool:
    total = 0
    for idx, ch in enumerate(reversed(digits)):
        num = int(ch)
        if idx % 2 == 1:
            num *= 2
            if num > 9:
                num -= 9
        total += num
    return total % 10 == 0


class PiiRedactor:
    """Scrubs PII and secrets from strings and nested JSON-like structures."""

    def __init__(
        self,
        *,
        enable_cloud_dlp: bool = False,
        project_id: str | None = None,
        location: str = "global",
        deidentify_template: str | None = None,
        dlp_client: Any | None = None,
    ) -> None:
        self._enable_cloud_dlp = enable_cloud_dlp and bool(project_id)
        self._project_id = project_id
        self._location = location
        self._deidentify_template = deidentify_template
        self._dlp_client = dlp_client

    def _get_dlp_client(self) -> Any:
        if self._dlp_client is None:
            from google.cloud import dlp_v2

            self._dlp_client = dlp_v2.DlpServiceClient()
        return self._dlp_client

    def _redact_with_cloud_dlp(self, text: str) -> tuple[str, list[str]]:
        client = self._get_dlp_client()
        parent = f"projects/{self._project_id}/locations/{self._location}"
        request: dict[str, Any] = {
            "parent": parent,
            "item": {"value": text},
            "inspect_config": {
                "info_types": [{"name": name} for name in _CLOUD_DLP_INFO_TYPES],
                "min_likelihood": "LIKELY",
            },
        }
        if self._deidentify_template:
            request["deidentify_template_name"] = self._deidentify_template
        else:
            request["deidentify_config"] = {
                "info_type_transformations": {
                    "transformations": [
                        {
                            "primitive_transformation": {
                                "replace_with_info_type_config": {},
                            }
                        }
                    ]
                }
            }

        response = client.deidentify_content(request=request)
        findings: list[str] = []
        overview = getattr(response, "overview", None)
        if overview is not None:
            for summary in getattr(overview, "transformation_summaries", ()):
                info_type = getattr(getattr(summary, "info_type", None), "name", "")
                if info_type:
                    findings.append(info_type)
        return str(response.item.value), findings

    def _redact_locally(self, text: str) -> tuple[str, list[str]]:
        scrubbed = text
        findings: list[str] = []

        for label, pattern in _LOCAL_PATTERNS:
            if label == "CREDIT_CARD":

                def _replace_cc(match: re.Match[str]) -> str:
                    digits = re.sub(r"\D", "", match.group(0))
                    if len(digits) == 16 and _passes_luhn(digits):
                        findings.append("CREDIT_CARD")
                        return "[REDACTED_CREDIT_CARD]"
                    return match.group(0)

                scrubbed = pattern.sub(_replace_cc, scrubbed)
                continue

            if label == "PERSON_NAME":

                def _replace_name(match: re.Match[str]) -> str:
                    findings.append("PERSON_NAME")
                    return match.group(0).replace(match.group(1), "[REDACTED_PERSON_NAME]")

                scrubbed = pattern.sub(_replace_name, scrubbed)
                continue

            replacement = f"[REDACTED_{label}]"
            new_text, count = pattern.subn(replacement, scrubbed)
            if count > 0:
                findings.extend([label] * count)
                scrubbed = new_text

        return scrubbed, findings

    def redact_text(self, text: str, *, use_cloud_dlp: bool = True) -> RedactionResult:
        """Redact PII and credentials from a plain string.

        Args:
            text: Input string to inspect and scrub.
            use_cloud_dlp: Set to False on ultra-hot logging paths if you want
                only the deterministic local pass without network RPC latency.

        Returns:
            A ``RedactionResult`` with the scrubbed text and detected categories.
        """
        if not text:
            return RedactionResult(text=text, redacted=False, findings=(), backend_used="local")

        # Always run the local pass first so credentials never leave the process.
        scrubbed, findings = self._redact_locally(text)
        backend = "local"

        if use_cloud_dlp and self._enable_cloud_dlp:
            try:
                scrubbed, dlp_findings = self._redact_with_cloud_dlp(scrubbed)
                findings.extend(dlp_findings)
                backend = "local+cloud_dlp"
            except Exception:
                # Fail safely onto the already-scrubbed local output (never emit raw text).
                backend = "local_fallback"

        unique_findings = tuple(dict.fromkeys(findings))
        return RedactionResult(
            text=scrubbed,
            redacted=bool(findings),
            findings=unique_findings,
            backend_used=backend,
        )

    def redact_value(
        self,
        value: Any,
        *,
        use_cloud_dlp: bool = False,
        _depth: int = 0,
    ) -> Any:
        """Recursively scrub strings and mask sensitive keys in nested structures."""
        if _depth > 8:
            return "[TRUNCATED_DEPTH]"
        if isinstance(value, str):
            return self.redact_text(value, use_cloud_dlp=use_cloud_dlp).text
        if isinstance(value, dict):
            cleaned: dict[Any, Any] = {}
            for key, item in value.items():
                key_str = str(key).lower()
                if key_str in _SENSITIVE_KEY_NAMES:
                    cleaned[key] = "[REDACTED_SENSITIVE_FIELD]"
                else:
                    cleaned[key] = self.redact_value(
                        item,
                        use_cloud_dlp=use_cloud_dlp,
                        _depth=_depth + 1,
                    )
            return cleaned
        if isinstance(value, list):
            return [
                self.redact_value(item, use_cloud_dlp=use_cloud_dlp, _depth=_depth + 1)
                for item in value
            ]
        if isinstance(value, tuple):
            return tuple(
                self.redact_value(item, use_cloud_dlp=use_cloud_dlp, _depth=_depth + 1)
                for item in value
            )
        return value


@lru_cache(maxsize=1)
def get_pii_redactor() -> PiiRedactor:
    """Return the cached ``PiiRedactor`` built from ``AgentSettings``."""
    cfg = get_settings()
    return PiiRedactor(
        enable_cloud_dlp=cfg.enable_cloud_dlp,
        project_id=cfg.google_cloud_project,
        location=cfg.cloud_dlp_location,
        deidentify_template=cfg.cloud_dlp_deidentify_template,
    )


def reset_pii_redactor_cache() -> None:
    """Clear the cached redactor singleton (primarily for tests)."""
    get_pii_redactor.cache_clear()
