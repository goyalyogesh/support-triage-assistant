"""Remove secrets and personal data BEFORE anything is sent to an LLM or stored.

Three layers, all fail closed:
1. PATTERNS: precise redaction, specific before generic. Over-redaction is acceptable; leaks are not.
2. SECOND_PASS: looser patterns that still consume the WHOLE secret (never just a prefix or marker).
3. find_secrets(): detection only (markers and prefixes included). If it still finds anything after
   1 and 2, redact() raises RedactionError and the ticket is not sent to the model at all.
"""
from __future__ import annotations

import bisect
import re

# One shared list of secret-looking field names, so the redactor and the backstop can't drift apart.
# "token" matches DB_TOKEN= / token: but not max_tokens= (plural) or "tokens per min".
# Every repetition is bounded and every split is unambiguous: an earlier "secret(?:[-_]?[a-z]+){0,2}"
# backtracked catastrophically and hung for minutes on "secret" * 3333 (see test_regexes_stay_fast_on_max_size_adversarial_input).
# "secret" + one single-class bounded run covers secret_key, SecretString, secretValue, secrets...
SECRET_NAMES = (r"api[-_]?key|access[-_]?key|secret[a-z0-9_-]{0,40}|private[-_]?key|access[-_]?token"
                r"|token|password|passwd|pwd|passphrase|credentials?|client[-_]?secret")
# Whitespace (newlines included) is bounded, so "password:\n  value" and wide alignment are covered.
_ASSIGN = rf"(?:{SECRET_NAMES})\\*[\"']?\s{{0,200}}[:=]\s{{0,200}}"

# Zero-width, so assignments nested inside another's value ("credentials: password:\n  x") are all found.
# Each attempt is bounded (names <= ~50 chars, whitespace <= 200), so scanning every position stays linear.
ASSIGN_AT = re.compile(rf"(?i)(?=({_ASSIGN}))")
PLACEHOLDER_LINE = re.compile(r"\[REDACTED_[A-Z_]{1,30}\][ \t]*")   # already redacted: leave as is

PATTERNS: list[tuple[str, re.Pattern, int]] = [
    # Lenient about dashes and suffixes (PGP "PRIVATE KEY BLOCK"); a missing END removes to the end of the text.
    ("private_key", re.compile(r"(?<!-)-{3,}[ \t]?BEGIN[A-Z ]{0,40}PRIVATE KEY[A-Z ]{0,20}-{3,}[\s\S]*?"
                               r"(?:(?<!-)-{3,}[ \t]?END[A-Z ]{0,40}PRIVATE KEY[A-Z ]{0,20}-{3,}|\Z)"), 0),
    # OpenAI keys anywhere (no \b: keys often follow a literal "\n", "%3D" or "_"). Masked forms (sk-proj-****abcd) don't match.
    ("api_key", re.compile(r"sk-(?:proj-|svcacct-|admin-)?(?=[A-Za-z0-9_-]{0,200}?[A-Za-z0-9]{8})[A-Za-z0-9_-]{20,}"), 0),
    ("github_token", re.compile(r"(?:gh[pousr]_|github_pat_)[A-Za-z0-9_]{10,}"), 0),
    ("slack_token", re.compile(r"xox[abprs]-[A-Za-z0-9-]+"), 0),
    ("jwt", re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]*"), 0),
    ("aws_key", re.compile(r"AKIA[0-9A-Z]{12,}"), 0),
    ("bearer", re.compile(r"(?i)(bearer\s+)(?!\[REDACTED)[A-Za-z0-9._~+/=-]{12,}"), 1),
    # Whole non-whitespace token, so a JWT or other token after "Basic" isn't split.
    ("basic_auth", re.compile(r"(?i)(basic\s+)(?!\[REDACTED)[A-Za-z0-9+/._~=-]{12,}"), 1),
    # name=value / name: value is handled by _assignment_spans: redact to the END OF THE LINE.
    # The lookbehind allows one start per run, so the unbounded local part stays linear and is consumed whole.
    ("email", re.compile(r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9-]{1,63}(?:\.[A-Za-z0-9-]{1,63}){0,8}\.[A-Za-z]{2,24}\b"), 0),
    ("phone", re.compile(r"(?<![\w-])(?:\+?1[ .-]?)?\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}(?![\w-])"), 0),
]

# Second pass: looser, but every pattern consumes the whole secret it matches.
SECOND_PASS: list[tuple[str, re.Pattern]] = [
    ("api_key", re.compile(r"sk-[A-Za-z0-9_-]{16,}")),
    ("github_token", re.compile(r"(?:gh[pousr]_|github_pat_)[A-Za-z0-9_]*")),
    ("slack_token", re.compile(r"xox[abprs]-[A-Za-z0-9-]*")),
    ("jwt", re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]*")),
    ("email", re.compile(r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9-]{1,63}\.[A-Za-z0-9.-]{1,253}")),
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
    # Independent of the redactor: an '@' after a separator, unless the run starts with the placeholder
    # (bounded, and (?![\\/]) stops backtracking inside slash runs) ...
    ("url_userinfo", re.compile(r":[\\/]+(?![\\/])(?!\[REDACTED_URL_USERINFO\]@)[^\s@]{1,1024}@")),
    # ... or a second '@' later in the same run as the placeholder.
    ("url_userinfo", re.compile(r"[\\/]{2}(?![\\/])(?!\[REDACTED_URL_USERINFO\]@)[^\s@]{1,1024}@")),
    ("url_userinfo", re.compile(r"\[REDACTED_URL_USERINFO\]@[^\s@]{0,1024}@")),
    # On a secret assignment line, anything but one lone placeholder counts as a leak.
    ("secret_value", re.compile(rf"(?im){_ASSIGN}(?!\s{{0,200}}\[REDACTED_[A-Z_]{{1,30}}\][ \t]*$)[^\s]")),
    ("email", re.compile(r"[A-Za-z0-9._%+-]@[A-Za-z0-9-]{1,63}\.")),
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
# The wide token (base64 '/', '+', '=' included, e.g. 40-char AWS secret keys) is judged as a whole.
TOKENISH = re.compile(r"[A-Za-z0-9_+/=-]{32,}")
# A '/'- or '='-separated piece that is a full object id or a plain lowercase path word is benign.
BENIGN_PART = re.compile(r"[a-z0-9_.-]*")


def _high_entropy(text: str, counts: dict[str, int]) -> str:
    """Independent of any secret name: long tokens mixing upper, lower and digits are treated as secrets
    (key bodies, unknown vendor tokens). Known OpenAI object ids are kept for debugging."""
    def sub(m: re.Match) -> str:
        tok = m.group(0)
        if not (re.search(r"[A-Z]", tok) and re.search(r"[a-z]", tok) and re.search(r"\d", tok)):
            return tok
        # Kept only when EVERY piece is a full object id or a plain path word (e.g. /v1/files/file-AbC12345).
        if all(SAFE_ID.fullmatch(p) or BENIGN_PART.fullmatch(p) for p in re.split(r"[/=]", tok)):
            return tok
        counts["high_entropy"] = counts.get("high_entropy", 0) + 1
        return "[REDACTED_HIGH_ENTROPY]"
    return TOKENISH.sub(sub, text)


# "scheme:" + slashes, or a scheme-relative "//" / "\\\\" with no scheme at all.
URL_SEP = re.compile(r":[\\/]+|[\\/]{2,}")
RUN = re.compile(r"\S*")
USERINFO_DONE = "[REDACTED_URL_USERINFO]"


def _userinfo_spans(text: str) -> list[tuple[int, int]]:
    """Possible credentials in "scheme://...@...", any scheme, glued to anything.
    Deliberately NOT a URL parser (every parser rule we tried had a gap: '@' in the name, '/' in the
    password, host:port look-alikes, length caps). Fail closed instead: after a ':' + slashes separator,
    take the whole non-whitespace run and treat everything up to its LAST '@' as userinfo. A rare URL
    with '@' in its path is over-redacted, which is acceptable; a leak is not.
    Linear and uncapped: each run is scanned once, and separators inside a scanned run are skipped."""
    spans, done = [], 0
    for m in URL_SEP.finditer(text):
        if m.end() <= done:
            continue
        end = RUN.match(text, m.end()).end()
        done = end
        at = text.rfind("@", m.end(), end)
        if at > m.end():
            spans.append((m.end(), at))
    return spans


def _assignment_spans(text: str) -> list[tuple[int, int]]:
    """Value of every secret assignment, from after "name: " to the end of the line the value starts on."""
    line_ends = [m.start() for m in re.finditer(r"[\r\n]", text)]
    spans = []
    for m in ASSIGN_AT.finditer(text):
        start = m.end(1)
        k = bisect.bisect_left(line_ends, start)
        end = line_ends[k] if k < len(line_ends) else len(text)
        if end > start and not PLACEHOLDER_LINE.fullmatch(text, start, end):
            spans.append((start, end))
    return spans


def _union_pass(text: str, counts: dict[str, int]) -> str:
    """Every rule finds its spans on the ORIGINAL text and the merged union is redacted at once, so no rule
    can destroy a marker (a name, "BEGIN", "Bearer", "://", a token prefix) that another rule needs."""
    spans: list[tuple[int, int, str]] = []
    for kind, pat, keep in PATTERNS:
        spans += [(m.end(keep) if keep else m.start(), m.end(), kind) for m in pat.finditer(text)]
    key_spans = [(a, b) for a, b, k in spans if k == "private_key"]
    for m in re.finditer(r"PRIVATE KEY", text):
        if not any(a <= m.start() < b for a, b in key_spans):
            raise RedactionError("could not fully redact: ['private_key'] (key marker outside a key block)")
    spans += [(a, b, "secret_value") for a, b in _assignment_spans(text)]
    spans += [(a, b, "url_userinfo") for a, b in _userinfo_spans(text) if text[a:b] != USERINFO_DONE]
    merged: list[list] = []
    for a, b, kind in sorted(spans):
        if a >= b:
            continue
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b, kind])
    parts, last = [], 0
    for a, b, kind in merged:
        counts[kind] = counts.get(kind, 0) + 1
        parts += [text[last:a], f"[REDACTED_{kind.upper()}]"]
        last = b
    return "".join(parts) + text[last:]


def redact(text: str) -> tuple[str, dict[str, int]]:
    counts: dict[str, int] = {}
    text = _union_pass(text, counts)
    for kind, pat in SECOND_PASS:
        text = _apply(text, counts, kind, pat)
    text = _high_entropy(text, counts)
    if left := find_secrets(text):
        raise RedactionError(f"could not fully redact: {left}")
    return text, counts


def find_secrets(text: str) -> list[str]:
    """Kinds of secrets (or secret fragments) still present. Detection only; used as the final gate."""
    found = {kind for kind, pat in BACKSTOP if pat.search(text)}
    if any(text[a:b] != USERINFO_DONE for a, b in _userinfo_spans(text)):
        found.add("url_userinfo")
    return sorted(found)
