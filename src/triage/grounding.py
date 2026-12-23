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
# Link candidates the way browsers read them: any "scheme:" followed by slashes OR backslashes, or a
# scheme-relative "//host" / "\\host". Taken up to whitespace, then validated strictly.
# No lookbehind: a scheme glued to other text ("-https:/x", "1ftp://x") is still a link to a browser.
# Every alternative is bounded or single-class, so the scan stays linear.
URL = re.compile(r"(?:https?:[\\/]*|[a-z][a-z0-9+.-]{0,30}:[\\/]+|[\\/]{2,})\S+", re.I)
API_OK = re.compile(r"^https://api\.openai\.com(?:/v1(?:/[\w./-]*)?)?$")
TRAIL = "\"'`)]}>.,;:!?"
TLDS = r"com|net|org|io|ai|dev|co|app|xyz|info|biz|me|ly|link|site|online|top|ru|cn|tk|gg|sh|to|us|uk|ca|de"
TLD_SET = set(TLDS.split("|"))
# Dotted runs with no length or label-count limit (labels are one class split by '.', so matching is
# linear). Which runs are hosts is decided in code: every www.* name, plus names ending in a common TLD.
# (Code-like tokens such as main.py or asyncio.gather don't end in these.) ASCII-only boundaries, so a
# domain next to CJK text or '_' is still found.
DOTTED = re.compile(r"(?<![A-Za-z0-9@.-])[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")


MAX_HOSTS_PER_RUN = 3
MAX_PROBLEMS = 20


def bare_hosts(text: str) -> list[str]:
    out = []
    for m in DOTTED.finditer(text):
        labels = m.group(0).lower().split(".")
        if labels[0] == "www":
            out.append(".".join(labels))
        # Prefixes ending in a listed TLD are hosts: "evil.com.Then" or "evil.com.x" still yields evil.com.
        # At most MAX_HOSTS_PER_RUN per run keeps the output linear; any of them that is unexpected is
        # already a problem, so the cap fails closed (a long run of hosts can't hide one past the cap).
        found = 0
        for i in range(1, len(labels)):
            if labels[i] in TLD_SET:
                out.append(".".join(labels[:i + 1])[:253])
                found += 1
                if found == MAX_HOSTS_PER_RUN:
                    break
    return out
ALWAYS_OK_HOSTS = {"status.openai.com", "api.openai.com", "platform.openai.com", "help.openai.com", "openai.com"}


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()


def _link_problem(url: str, allowed_urls: set[str]) -> str | None:
    """None if the link is allowed, else why not. Fails closed on anything odd."""
    url = url.rstrip(TRAIL)
    if "\\" in url or re.search(r"[\x00-\x1f\x7f]", url):
        return "link contains backslashes or control characters"
    if not url.lower().startswith("https://") or url[8:9] in ("/", "\\"):
        return "link is not a plain https:// link"
    try:
        p = urlsplit(url)
        port = p.port
    except ValueError:
        return "malformed link"
    if p.scheme.lower() != "https":
        return "link is not https"
    if "@" in p.netloc or port not in (None, 443):
        return "link has userinfo or a non-default port"
    canon = f"https://{(p.hostname or '').lower()}{p.path.rstrip('/')}"
    if p.query or p.fragment:
        canon += "?"   # runbook links have no query or fragment, so these never match
    if canon in allowed_urls or API_OK.match(canon):
        return None
    return "link not in runbook"


def _canon_link(url: str) -> str:
    p = urlsplit(url)
    return f"https://{(p.hostname or '').lower()}{p.path.rstrip('/')}"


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

    allowed_urls = {_canon_link(l) for l in rb.links} | {"https://status.openai.com"}
    allowed_hosts = {urlsplit(l).hostname for l in rb.links} | ALWAYS_OK_HOSTS
    for name, text in _text_fields(out):
        for url in URL.findall(text):
            if why := _link_problem(url, allowed_urls):
                problems.append(f"{name}: {why} ({rb.id.value}): {url[:80]}")
        for host in bare_hosts(URL.sub(" ", text)):
            h = host.lower().removeprefix("www.")
            if h not in allowed_hosts:
                problems.append(f"{name}: unexpected domain '{host[:80]}'")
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
    # Deduplicated and capped: the list goes back to the model in the retry payload.
    return list(dict.fromkeys(problems))[:MAX_PROBLEMS]
