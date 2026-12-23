"""Checks on the LLM's answer. Any problem -> one retry with the problems as feedback -> else needs_review."""
from __future__ import annotations

import re

from .models import Category, Escalation, RuleHit, TriageOut
from .redact import find_secrets
from .runbooks import Runbook

PROMISES = re.compile(r"\b(refund|reimburse|compensat\w*|credit(?:s)? (?:to|on) your account|free credits?|"
                      r"we (?:will|'ll) (?:give|issue|add) (?:you )?(?:a |some )?credit|guarantee[sd]?|SLA credit)\b", re.I)
URL = re.compile(r"https?://[^\s)\]>\"'`,]+")


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()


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
    allowed_links = {l.rstrip("/") for l in rb.links} | {"https://status.openai.com"}
    for url in URL.findall(out.reply):
        if url.rstrip("/.") not in allowed_links:
            problems.append(f"reply: link not in runbook {rb.id.value}: {url}")
    if PROMISES.search(out.reply):
        problems.append(f"reply: makes a promise only billing can make ('{PROMISES.search(out.reply).group(0)}')")
    if leaked := find_secrets(out.reply):
        problems.append(f"reply: contains secrets {leaked}")
    t = _norm(ticket)
    for q in out.evidence:
        if _norm(q) and _norm(q) not in t:
            problems.append(f"evidence: quote not found in ticket: '{q[:60]}'")
    if out.category == Category.needs_info and out.escalation != Escalation.needs_info:
        problems.append("escalation: needs_info tickets must escalate as needs_info")
    return problems
