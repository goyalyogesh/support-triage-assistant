"""Checks on the LLM's answer. Any problem -> one retry with the problems as feedback -> else needs_review.

Link, promise and secret checks run over EVERY free-text field the model writes (reply, root cause, fix steps,
questions, escalation reason), not just the reply, since any of them is shown to the engineer and may be copied.
"""
from __future__ import annotations

import re
from urllib.parse import urlsplit

from .models import Category, Escalation, RuleHit, TriageOut
from .redact import find_secrets
from .runbooks import Runbook

# Commitments only the billing team can make. Plain mentions like "check your credit balance" are fine.
PROMISES = re.compile(
    r"\b(?:refund\w*|reimburs\w*|compensat\w*|guarantee\w*)\b"
    r"|\b(?:service|sla|free|bonus|courtesy|goodwill)\s+credits?\b"
    r"|\bcredits?\s+(?:of|worth)\s+[$€£]?\d"
    r"|\bcredit(?:ed)?\s+(?:to|on|back\s+to|into)\s+your\s+account\b"
    r"|\bwe(?:'ll|\s+will|\s+can|\s+are\s+going\s+to)\s+(?:\w+\s+){0,2}(?:give|issue|add|grant|apply|provide|offer|send|credit)\w*\b[^.!?\n]{0,30}\bcredits?\b"
    r"|\byou(?:'ll|\s+will)\s+(?:receive|get|be\s+given)\b[^.!?\n]{0,30}\bcredits?\b",
    re.I)
URL = re.compile(r"\bhttps?://[^\s)\]>\"'`,]+", re.I)
TLDS = r"com|net|org|io|ai|dev|co|app|xyz|info|biz|me|ly|link|site|online|top|ru|cn|tk|gg|sh|to|us|uk|ca|de"
BARE_HOST = re.compile(rf"(?<![\w@./-])(?:www\.)?(?:[a-z0-9-]+\.)+(?:{TLDS})\b(?![\w-])", re.I)
ALWAYS_OK_HOSTS = {"status.openai.com", "api.openai.com", "platform.openai.com", "help.openai.com", "openai.com"}


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()


def _canon(url: str) -> str:
    p = urlsplit(url.rstrip(".,;:!?"))
    return f"{p.scheme.lower()}://{(p.hostname or '').lower()}{p.path.rstrip('/')}"


def _text_fields(out: TriageOut) -> list[tuple[str, str]]:
    fields = [("reply", out.reply), ("root_cause", out.root_cause), ("escalation_reason", out.escalation_reason)]
    fields += [(f"fix_steps[{i}]", s.text) for i, s in enumerate(out.fix_steps)]
    fields += [(f"questions[{i}]", q) for i, q in enumerate(out.questions_for_customer)]
    return fields


def check(out: TriageOut, books: dict[Category, Runbook], ticket: str, rule: RuleHit | None,
          forced: Category | None = None) -> list[str]:
    problems: list[str] = []
    rb = books[out.category]
    expected = forced or (rule.category if rule else None)
    if expected and out.category != expected:
        why = "batch context" if forced else f"rule '{rule.rule}' ({rule.evidence})"
        problems.append(f"category: {why} says {expected.value}, answer says {out.category.value}")
    if not out.fix_steps and out.category != Category.needs_info:
        problems.append("fix_steps: empty")
    for st in out.fix_steps:
        if st.step_id not in rb.steps:
            problems.append(f"fix_steps: '{st.step_id}' is not a step of runbook {rb.id.value}")
    if out.escalation not in rb.escalation:
        problems.append(f"escalation: {out.escalation.value} not allowed for {rb.id.value} "
                        f"(allowed: {', '.join(e.value for e in rb.escalation)})")
    if out.category == Category.needs_info and out.escalation != Escalation.needs_info:
        problems.append("escalation: needs_info tickets must escalate as needs_info")

    allowed_urls = {_canon(l) for l in rb.links} | {"https://status.openai.com"}
    allowed_hosts = {urlsplit(l).hostname for l in rb.links} | ALWAYS_OK_HOSTS
    for name, text in _text_fields(out):
        for url in URL.findall(text):
            c = _canon(url)
            # API endpoints in example commands (e.g. curl https://api.openai.com/v1/models) are fine
            if c not in allowed_urls and urlsplit(c).hostname != "api.openai.com":
                problems.append(f"{name}: link not in runbook {rb.id.value}: {url}")
        for host in BARE_HOST.findall(URL.sub(" ", text)):
            h = host.lower().removeprefix("www.")
            if h not in allowed_hosts:
                problems.append(f"{name}: unexpected domain '{host}'")
        if m := PROMISES.search(text):
            problems.append(f"{name}: makes a promise only billing can make ('{m.group(0)}')")
        if leaked := find_secrets(text):
            problems.append(f"{name}: contains secrets {leaked}")

    t = _norm(ticket)
    for q in out.evidence:
        if _norm(q) and _norm(q) not in t:
            problems.append(f"evidence: quote not found in ticket: '{q[:60]}'")
        if leaked := find_secrets(q):
            problems.append(f"evidence: contains secrets {leaked}")
    return problems
