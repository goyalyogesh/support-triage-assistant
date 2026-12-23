"""Pull hard facts out of messy ticket text (stack traces, JSON, curl output, prose). Pure regex, no LLM."""
from __future__ import annotations

import re

from .models import Signals

STATUS_PATTERNS = [
    r"Error code:\s*(\d{3})",              # openai-python: "Error code: 429 - {...}"
    r"HTTP/\d(?:\.\d)?\s+(\d{3})",          # curl -i / raw HTTP
    r"\bstatus(?:[ _]?code)?[\"']?\s*[:=]\s*(\d{3})\b",
    r"\b(\d{3})\s+(?:Unauthorized|Forbidden|Not Found|Too Many Requests|Bad Request|Internal Server Error|Bad Gateway|Service Unavailable|Gateway Timeout)\b",
    r"\bgot (?:a )?(\d{3})\b",
]
EXCEPTIONS = r"\b(AuthenticationError|PermissionDeniedError|RateLimitError|BadRequestError|NotFoundError|InternalServerError|APIConnectionError|APITimeoutError|UnprocessableEntityError|ConflictError|APIStatusError)\b"
MODEL = r"\b(gpt-[\w.-]*\w|o[1-9](?:-[\w-]*\w)?|chatgpt-[\w.-]*\w|text-embedding-[\w-]*\w|dall-e-\d|gpt-image-\d|whisper-1|tts-1(?:-hd)?|davinci-002|babbage-002)\b"
KEYWORDS = {
    "ssl": r"CERTIFICATE_VERIFY_FAILED|SSLError|SSLCertVerificationError|self[- ]signed certificate",
    "proxy": r"\bproxy\b|407 Proxy",
    "dns": r"ENOTFOUND|getaddrinfo|Name or service not known|nodename nor servname",
    "connection": r"ECONNRESET|ECONNREFUSED|Connection error|Connection reset",
    "timeout": r"timed out|Timeout|ETIMEDOUT",
    "overloaded": r"overloaded",
    "legacy_sdk": r"openai\.ChatCompletion|openai\.Completion\b|no longer supported in openai>=1\.0\.0",
    "max_context": r"maximum context length",
    "billing": r"billing|quota|credit",
}


def extract(text: str) -> Signals:
    s = Signals()
    for pat in STATUS_PATTERNS:
        m = re.search(pat, text, re.I)
        if m and 100 <= int(m.group(1)) <= 599:
            s.status = int(m.group(1))
            break
    # JSON or Python-dict style: 'type': 'insufficient_quota' / "code": "rate_limit_exceeded"
    if m := re.search(r"""["']type["']\s*:\s*["']([a-z_]+)["']""", text):
        s.error_type = m.group(1)
    if m := re.search(r"""["']code["']\s*:\s*["']([a-z_]+)["']""", text):
        s.error_code = m.group(1)
    if m := re.search(EXCEPTIONS, text):
        s.exception = m.group(1)
    s.request_ids = sorted(set(re.findall(r"\breq_[A-Za-z0-9]{8,}\b", text)))
    s.models = sorted({m for m in re.findall(MODEL, text) if not m.startswith("gpt-") or len(m) > 4})
    if m := re.search(r"\bopenai(?:==|@|/|-python/| version:?\s*|\s+v?)(\d+\.\d+(?:\.\d+)?)", text, re.I):
        s.sdk = f"openai {m.group(1)}"
    if re.search(r"Traceback \(most recent call last\)|File \".*\.py\"", text):
        s.language = "python"
    elif re.search(r"node_modules|at .*\.(?:m?js|ts):\d+|\bnpm\b", text):
        s.language = "node"
    elif re.search(r"\bcurl\b", text):
        s.language = "curl"
    s.timestamps = re.findall(r"\b\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?", text)
    if m := re.search(r"\((RPM|TPM|RPD|TPD|IPM)\)", text):
        s.rate_limit_kind = m.group(1)
    s.keywords = [k for k, pat in KEYWORDS.items() if re.search(pat, text, re.I)]
    return s
