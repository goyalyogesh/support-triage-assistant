"""High-precision rules. They fire only on unambiguous signals (exact error codes, exact phrases).

Rules exist because exact codes are cheap and certain, and an LLM can still mix up look-alikes
(the classic: every 429 treated as "slow down" when the customer is actually out of quota).
When a rule fires, its category is passed to the LLM as a strong hint and checked afterwards.
"""
from __future__ import annotations

import re

from .models import Category, RuleHit, Signals

C = Category


def apply_rules(text: str, s: Signals) -> RuleHit | None:
    code, typ = s.error_code or "", s.error_type or ""

    def hit(rule: str, cat: Category, evidence: str) -> RuleHit:
        return RuleHit(rule=rule, category=cat, evidence=evidence)

    # 429 split: quota first, it's the one that must never be confused with a rate limit
    if "insufficient_quota" in (code, typ) or re.search(r"exceeded your current quota", text, re.I):
        return hit("quota_code", C.quota_insufficient, "insufficient_quota / 'exceeded your current quota'")
    if code == "rate_limit_exceeded" or re.search(r"Rate limit reached for", text):
        return hit("rate_limit_code", C.rate_limit, "rate_limit_exceeded / 'Rate limit reached for'")
    if code == "context_length_exceeded" or "max_context" in s.keywords:
        return hit("context_length", C.context_length, "context_length_exceeded / 'maximum context length'")
    if code == "invalid_api_key" or re.search(r"Incorrect API key provided|You didn't provide an API key", text):
        return hit("invalid_key", C.auth_invalid_key, "invalid_api_key / 'Incorrect API key provided'")
    if code == "unsupported_country_region_territory":
        return hit("region", C.permission_model_access, "unsupported_country_region_territory")
    if re.search(r"OpenAI-(?:Organization|Project) header|No such organization|must be a member of an organization", text, re.I):
        return hit("org_header", C.auth_wrong_org_or_project, "organization/project header mismatch")
    if "legacy_sdk" in s.keywords:
        return hit("legacy_sdk", C.client_environment, "openai>=1.0.0 migration error")
    if "ssl" in s.keywords:
        return hit("ssl", C.client_environment, "SSL certificate verification failed")
    if "dns" in s.keywords:
        return hit("dns", C.client_environment, "DNS lookup failed")
    if code in ("unsupported_parameter", "invalid_json_schema") or re.search(
            r"Unrecognized request argument supplied|We could not parse the JSON body", text):
        return hit("invalid_param", C.invalid_params, code or "unrecognized argument / unparseable JSON body")
    # Deliberately NO rule for "The model X does not exist or you do not have access to it":
    # it can mean a typo (not_found) or missing access (permission). That's the LLM's job.
    return None
