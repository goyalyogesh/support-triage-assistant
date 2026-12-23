"""Remove secrets and personal data BEFORE anything is sent to an LLM or stored.

Three layers, all fail closed:
1. PATTERNS: precise redaction, specific before generic. Over-redaction is acceptable; leaks are not.
2. SECOND_PASS: looser patterns that still consume the WHOLE secret (never just a prefix or marker).
3. find_secrets(): detection only (markers and prefixes included). If it still finds anything after
   1 and 2, redact() raises RedactionError and the ticket is not sent to the model at all.
"""
from __future__ import annotations

import re

# One shared list of secret-looking field names, so the redactor and the backstop can't drift apart.
# "token" matches DB_TOKEN= / token: but not max_tokens= (plural) or "tokens per min".
SECRET_NAMES = (r"api[-_]?key|(?:secret[-_]?)?access[-_]?key|secret(?:[-_]?[a-z]+){0,2}|private[-_]?key|access[-_]?token"
                r"|token|password|passwd|pwd|passphrase|credentials?|client[-_]?secret")
_ASSIGN = rf"(?:{SECRET_NAMES})\\*[\"']?\s*[:=]\s*"

PATTERNS: list[tuple[str, re.Pattern, int]] = [
    ("private_key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)"), 0),
    # OpenAI keys anywhere (no \b: keys often follow a literal "\n", "%3D" or "_"). Masked forms (sk-proj-****abcd) don't match.
    ("api_key", re.compile(r"sk-(?:proj-|svcacct-|admin-)?(?=[A-Za-z0-9_-]*[A-Za-z0-9]{8})[A-Za-z0-9_-]{20,}"), 0),
    ("github_token", re.compile(r"(?:gh[pousr]_|github_pat_)[A-Za-z0-9_]{10,}"), 0),
    ("slack_token", re.compile(r"xox[abprs]-[A-Za-z0-9-]+"), 0),
    ("jwt", re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]*"), 0),
    ("aws_key", re.compile(r"AKIA[0-9A-Z]{12,}"), 0),
    ("url_userinfo", re.compile(r"(?i)([a-z][a-z0-9+.-]*:[\\/]+)[^/\s:@]*:[^/\s@]+(?=@)"), 1),
    ("bearer", re.compile(r"(?i)(bearer\s+)(?!\[REDACTED)[A-Za-z0-9._~+/=-]{12,}"), 1),
    ("basic_auth", re.compile(r"(?i)(basic\s+)(?!\[REDACTED)[A-Za-z0-9+/]{12,}={0,2}"), 1),
    # name=value / name: value -> redact to the END OF THE LINE. Over-redaction is fine; parsing quotes isn't worth the risk.
    ("secret_value", re.compile(rf"(?i)({_ASSIGN})(?!\\*[\"']?\[REDACTED)[^\r\n]+"), 1),
    ("email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), 0),
    ("phone", re.compile(r"(?<![\w-])(?:\+?1[ .-]?)?\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}(?![\w-])"), 0),
]

# Second pass: looser, but every pattern consumes the whole secret it matches.
SECOND_PASS: list[tuple[str, re.Pattern]] = [
    ("api_key", re.compile(r"sk-[A-Za-z0-9_-]{16,}")),
    ("github_token", re.compile(r"(?:gh[pousr]_|github_pat_)[A-Za-z0-9_]*")),
    ("slack_token", re.compile(r"xox[abprs]-[A-Za-z0-9-]*")),
    ("jwt", re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]*")),
    ("email", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z0-9.-]+")),
]

# Detection only (may match just a prefix or a marker). Safe ids (req_, org-, proj_, file-) never match.
BACKSTOP: list[tuple[str, re.Pattern]] = [
    ("api_key", re.compile(r"sk-[A-Za-z0-9_-]{16,}")),
    ("github_token", re.compile(r"gh[pousr]_[A-Za-z0-9]{8,}|github_pat_")),
    ("slack_token", re.compile(r"xox[abprs]-")),
    ("jwt", re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.")),
    ("aws_key", re.compile(r"AKIA[0-9A-Z]{12,}")),
    ("private_key", re.compile(r"PRIVATE KEY")),
    ("bearer", re.compile(r"(?i)bearer\s+(?!\[REDACTED)[A-Za-z0-9._~+/=-]{12,}")),
    ("basic_auth", re.compile(r"(?i)\bbasic\s+(?!\[REDACTED)[A-Za-z0-9+/]{12,}")),
    ("url_userinfo", re.compile(r"(?i)[a-z][a-z0-9+.-]*:[\\/]+(?!\[REDACTED)[^/\s@]*:[^/\s@]+@")),
    ("secret_value", re.compile(rf"(?i){_ASSIGN}\\*[\"']?(?!\[REDACTED)\S{{4,}}")),
    ("email", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z0-9.-]+")),
]


class RedactionError(RuntimeError):
    """A secret survived redaction. Fail closed: nothing is sent to the model."""


def _apply(text: str, counts: dict[str, int], kind: str, pat: re.Pattern, keep: int = 0) -> str:
    def sub(m: re.Match) -> str:
        counts[kind] = counts.get(kind, 0) + 1
        return (m.group(keep) if keep else "") + f"[REDACTED_{kind.upper()}]"
    return pat.sub(sub, text)


SAFE_ID = re.compile(r"^(?:req_|org-|proj_|file-|ft:|asst_|thread_|run_|batch_|vs_|msg_|call_|chatcmpl-|resp_)")
TOKENISH = re.compile(r"[A-Za-z0-9_+/=-]{32,}")


def _high_entropy(text: str, counts: dict[str, int]) -> str:
    """Independent of any secret name: long tokens mixing upper, lower and digits are treated as secrets
    (key bodies, unknown vendor tokens). Known OpenAI object ids are kept for debugging."""
    def sub(m: re.Match) -> str:
        tok = m.group(0)
        if SAFE_ID.match(tok) or not (re.search(r"[A-Z]", tok) and re.search(r"[a-z]", tok) and re.search(r"\d", tok)):
            return tok
        counts["high_entropy"] = counts.get("high_entropy", 0) + 1
        return "[REDACTED_HIGH_ENTROPY]"
    return TOKENISH.sub(sub, text)


def redact(text: str) -> tuple[str, dict[str, int]]:
    counts: dict[str, int] = {}
    for kind, pat, keep in PATTERNS:
        text = _apply(text, counts, kind, pat, keep)
    for kind, pat in SECOND_PASS:
        text = _apply(text, counts, kind, pat)
    text = _high_entropy(text, counts)
    if left := find_secrets(text):
        raise RedactionError(f"could not fully redact: {left}")
    return text, counts


def find_secrets(text: str) -> list[str]:
    """Kinds of secrets (or secret fragments) still present. Detection only; used as the final gate."""
    return sorted({kind for kind, pat in BACKSTOP if pat.search(text)})
