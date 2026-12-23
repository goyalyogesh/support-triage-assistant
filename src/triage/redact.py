"""Remove secrets and personal data BEFORE anything is sent to an LLM or stored.

Order matters: specific patterns run before generic ones. Over-redaction is acceptable; leaks are not.
`find_secrets` is a separate, looser backstop used to check LLM payloads and outputs, so a gap in one
regex doesn't silently become a gap in the check.
"""
from __future__ import annotations

import re

# (kind, pattern, group to keep in front of the placeholder: 0 = none)
PATTERNS: list[tuple[str, re.Pattern, int]] = [
    ("private_key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)"), 0),
    # OpenAI keys anywhere (no \b: keys often follow a literal "\n", "%3D" or "_"). Masked forms (sk-proj-****abcd) don't match.
    ("api_key", re.compile(r"sk-(?:proj-|svcacct-|admin-)?(?=[A-Za-z0-9_-]*[A-Za-z0-9]{8})[A-Za-z0-9_-]{20,}"), 0),
    ("github_token", re.compile(r"(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{22,}"), 0),
    ("slack_token", re.compile(r"xox[abprs]-[A-Za-z0-9-]{10,}"), 0),
    ("jwt", re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"), 0),
    ("aws_key", re.compile(r"AKIA[0-9A-Z]{16}"), 0),
    ("url_userinfo", re.compile(r"(?i)(https?://)[^/\s:@]+:[^/\s@]+(?=@)"), 1),
    ("bearer", re.compile(r"(?i)(bearer\s+)(?!\[REDACTED)[A-Za-z0-9._~+/=-]{16,}"), 1),
    ("basic_auth", re.compile(r"(?i)(basic\s+)(?!\[REDACTED)[A-Za-z0-9+/]{12,}={0,2}"), 1),
    # key=value / key: value for secret-looking names (OPENAI_API_KEY=..., "password": "...", token: ...)
    # key=value / key: value for secret-looking names. Handles JSON, escaped quotes (\\") and quoted values with spaces.
    ("secret_value", re.compile(r"""(?i)((?:api[-_]?key|secret|access[-_]?token|token|password|passwd)\\*["']?\s*[:=]\s*)"""
                                r"""(?:(\\*["'])(?!\[REDACTED)(.{4,}?)\2|(?!\\*["'])(?!\[REDACTED)([^\s,;}{]{6,}))"""), 1),
    ("email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), 0),
    ("phone", re.compile(r"(?<![\w-])(?:\+?1[ .-]?)?\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}(?![\w-])"), 0),
]

# Looser detectors for the backstop check. Safe ids (req_..., org-..., proj_..., file-...) never match these.
BACKSTOP: list[tuple[str, re.Pattern]] = [
    ("api_key", re.compile(r"sk-[A-Za-z0-9_-]{16,}")),
    ("github_token", re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}|github_pat_")),
    ("slack_token", re.compile(r"xox[abprs]-")),
    ("jwt", re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.")),
    ("aws_key", re.compile(r"AKIA[0-9A-Z]{12,}")),
    ("private_key", re.compile(r"PRIVATE KEY-----")),
    ("bearer", re.compile(r"(?i)bearer\s+(?!\[REDACTED)[A-Za-z0-9._~+/=-]{12,}")),
    ("email", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z0-9.-]+")),
    ("secret_value", re.compile(r"(?i)(?:api[-_]?key|secret|access[-_]?token|password|passwd)\\*[\"']?\s*[:=]\s*\\*[\"']?(?!\[REDACTED)[^\s\"',;}{\\]{6,}")),
    ("basic_auth", re.compile(r"(?i)\bbasic\s+(?!\[REDACTED)[A-Za-z0-9+/]{12,}")),
    ("url_userinfo", re.compile(r"(?i)https?://(?!\[REDACTED)[^/\s@]+:[^/\s@]+@")),
]


class RedactionError(RuntimeError):
    """A secret survived redaction. Fail closed: nothing is sent to the model."""


def redact(text: str) -> tuple[str, dict[str, int]]:
    counts: dict[str, int] = {}
    for kind, pat, keep in PATTERNS:
        def sub(m: re.Match, kind=kind, keep=keep) -> str:
            counts[kind] = counts.get(kind, 0) + 1
            return (m.group(keep) if keep else "") + f"[REDACTED_{kind.upper()}]"
        text = pat.sub(sub, text)
    # Second pass: anything the looser backstop still sees is removed too, so "detected" always implies "redacted".
    for kind, pat in BACKSTOP:
        def sub2(m: re.Match, kind=kind) -> str:
            counts[kind] = counts.get(kind, 0) + 1
            return f"[REDACTED_{kind.upper()}]"
        text = pat.sub(sub2, text)
    return text, counts


def find_secrets(text: str) -> list[str]:
    """Kinds of secrets still present (independent backstop for prompts and outputs)."""
    return sorted({kind for kind, pat in BACKSTOP if pat.search(text)})
