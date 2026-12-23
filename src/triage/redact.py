"""Remove secrets and personal data BEFORE anything is sent to an LLM or stored.

Order matters: specific patterns (API keys) run before generic ones (long tokens).
"""
from __future__ import annotations

import re

PATTERNS: list[tuple[str, re.Pattern]] = [
    # OpenAI keys: sk-..., sk-proj-..., sk-svcacct-..., sk-admin-...  Masked forms (sk-proj-****abcd) are left alone.
    ("api_key", re.compile(r"\bsk-(?:proj-|svcacct-|admin-)?(?=[A-Za-z0-9_-]*[A-Za-z0-9]{8})[A-Za-z0-9_-]{20,}")),
    ("bearer", re.compile(r"(?i)(bearer\s+)(?!\[REDACTED)[A-Za-z0-9._~+/=-]{16,}")),
    ("aws_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("phone", re.compile(r"(?<![\w-])(?:\+?1[ .-]?)?\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}(?![\w-])")),
]


def redact(text: str) -> tuple[str, dict[str, int]]:
    counts: dict[str, int] = {}
    for kind, pat in PATTERNS:
        def sub(m: re.Match, kind=kind) -> str:
            counts[kind] = counts.get(kind, 0) + 1
            prefix = m.group(1) if kind == "bearer" else ""
            return f"{prefix}[REDACTED_{kind.upper()}]"
        text = pat.sub(sub, text)
    return text, counts


def find_secrets(text: str) -> list[str]:
    """Kinds of secrets still present (used to check prompts and outputs)."""
    return [kind for kind, pat in PATTERNS if kind != "phone" and pat.search(text)]
