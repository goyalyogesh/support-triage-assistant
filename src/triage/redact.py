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
# Every repetition is bounded and every split is unambiguous: an earlier "secret(?:[-_]?[a-z]+){0,2}"
# backtracked catastrophically and hung for minutes on "secret" * 3333 (see test_redact_is_linear_time).
SECRET_NAMES = (r"api[-_]?key|(?:secret[-_]?)?access[-_]?key|secret(?:[-_][a-z0-9]{1,20}){0,2}"
                r"|secret(?:key|token|accesskey)|private[-_]?key|access[-_]?token"
                r"|token|password|passwd|pwd|passphrase|credentials?|client[-_]?secret")
_ASSIGN = rf"(?:{SECRET_NAMES})\\*[\"']?[ \t]{{0,20}}[:=][ \t]{{0,20}}"

PATTERNS: list[tuple[str, re.Pattern, int]] = [
    ("private_key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)"), 0),
    # OpenAI keys anywhere (no \b: keys often follow a literal "\n", "%3D" or "_"). Masked forms (sk-proj-****abcd) don't match.
    ("api_key", re.compile(r"sk-(?:proj-|svcacct-|admin-)?(?=[A-Za-z0-9_-]{0,200}?[A-Za-z0-9]{8})[A-Za-z0-9_-]{20,}"), 0),
    ("github_token", re.compile(r"(?:gh[pousr]_|github_pat_)[A-Za-z0-9_]{10,}"), 0),
    ("slack_token", re.compile(r"xox[abprs]-[A-Za-z0-9-]+"), 0),
    ("jwt", re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]*"), 0),
    ("aws_key", re.compile(r"AKIA[0-9A-Z]{12,}"), 0),
    ("url_userinfo", re.compile(r"(?i)(?<![a-z0-9+.-])([a-z][a-z0-9+.-]{0,20}:[\\/]{1,5})[^/\s:@]{0,256}:[^/\s@]{1,256}(?=@)"), 1),
    ("bearer", re.compile(r"(?i)(bearer\s+)(?!\[REDACTED)[A-Za-z0-9._~+/=-]{12,}"), 1),
    ("basic_auth", re.compile(r"(?i)(basic\s+)(?!\[REDACTED)[A-Za-z0-9+/]{12,}={0,2}"), 1),
    # name=value / name: value -> redact to the END OF THE LINE. Over-redaction is fine; parsing quotes isn't worth the risk.
    # Skipped only when the whole rest of the line is already a single placeholder.
    ("secret_value", re.compile(rf"(?im)({_ASSIGN})(?![ \t]*\[REDACTED_[A-Z_]{{1,30}}\][ \t]*$)[^\r\n]+"), 1),
    ("email", re.compile(r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9-]{1,63}(?:\.[A-Za-z0-9-]{1,63}){0,8}\.[A-Za-z]{2,24}\b"), 0),
    ("phone", re.compile(r"(?<![\w-])(?:\+?1[ .-]?)?\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}(?![\w-])"), 0),
]

# Second pass: looser, but every pattern consumes the whole secret it matches.
SECOND_PASS: list[tuple[str, re.Pattern]] = [
    ("api_key", re.compile(r"sk-[A-Za-z0-9_-]{16,}")),
    ("github_token", re.compile(r"(?:gh[pousr]_|github_pat_)[A-Za-z0-9_]*")),
    ("slack_token", re.compile(r"xox[abprs]-[A-Za-z0-9-]*")),
    ("jwt", re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]*")),
    ("email", re.compile(r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9-]{1,63}\.[A-Za-z0-9.-]{1,253}")),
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
    ("url_userinfo", re.compile(r"(?i)(?<![a-z0-9+.-])[a-z][a-z0-9+.-]{0,20}:[\\/]{1,5}(?!\[REDACTED)[^/\s@]{0,256}:[^/\s@]{1,256}@")),
    # On a secret assignment line, anything but one lone placeholder counts as a leak.
    ("secret_value", re.compile(rf"(?im){_ASSIGN}(?![ \t]*\[REDACTED_[A-Z_]{{1,30}}\][ \t]*$)[^\s]")),
    ("email", re.compile(r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9-]{1,63}\.[A-Za-z0-9.-]{1,253}")),
]


class RedactionError(RuntimeError):
    """A secret survived redaction. Fail closed: nothing is sent to the model."""


def _apply(text: str, counts: dict[str, int], kind: str, pat: re.Pattern, keep: int = 0) -> str:
    def sub(m: re.Match) -> str:
        counts[kind] = counts.get(kind, 0) + 1
        return (m.group(keep) if keep else "") + f"[REDACTED_{kind.upper()}]"
    return pat.sub(sub, text)


# Exempt only a WHOLE token shaped like an OpenAI object id, never anything that merely starts with a prefix.
SAFE_ID = re.compile(r"(?:req|proj|asst|thread|run|batch|vs|msg|call|resp)_[A-Za-z0-9]{8,64}"
                     r"|(?:org|file|chatcmpl)-[A-Za-z0-9]{8,64}")
# '=' and '/' split tokens, so "name=VALUE" or "path/VALUE" has its value judged on its own.
TOKENISH = re.compile(r"[A-Za-z0-9_+-]{32,}")


def _high_entropy(text: str, counts: dict[str, int]) -> str:
    """Independent of any secret name: long tokens mixing upper, lower and digits are treated as secrets
    (key bodies, unknown vendor tokens). Known OpenAI object ids are kept for debugging."""
    def sub(m: re.Match) -> str:
        tok = m.group(0)
        if SAFE_ID.fullmatch(tok) or not (re.search(r"[A-Z]", tok) and re.search(r"[a-z]", tok) and re.search(r"\d", tok)):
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
