from conftest import tickets
from triage.extract import extract
from triage.models import Category
from triage.redact import find_secrets, redact
from triage.rules import apply_rules

KEY = "sk-proj-FAKE0example0key0for0tests0only0abc123xyz"


def test_redacts_keys_bearer_email_phone():
    text = f"key {KEY} hdr Authorization: Bearer abcdefghijklmnop1234 mail a.b@example.com call 416-555-0199"
    out, counts = redact(text)
    assert KEY not in out and "abcdefghijklmnop1234" not in out and "a.b@example.com" not in out and "555-0199" not in out
    assert counts == {"api_key": 1, "bearer": 1, "email": 1, "phone": 1}
    assert find_secrets(out) == []


def test_masked_keys_and_numbers_are_kept():
    text = "Incorrect API key provided: sk-proj-********Qx7f. Limit 30000, Used 28500 at 2026-12-21T09:02:11Z"
    assert redact(text) == (text, {})


def test_extracts_python_sdk_error():
    s = extract("openai.RateLimitError: Error code: 429 - {'error': {'message': 'Rate limit reached for gpt-4o-mini "
                "on requests per min (RPM): Limit 500', 'type': 'requests', 'code': 'rate_limit_exceeded'}} req_7f3a9c21b8e44d10")
    assert (s.status, s.error_code, s.error_type, s.exception, s.rate_limit_kind) == (
        429, "rate_limit_exceeded", "requests", "RateLimitError", "RPM")
    assert s.models == ["gpt-4o-mini"] and s.request_ids == ["req_7f3a9c21b8e44d10"]


def test_extracts_node_and_keywords():
    s = extract("Error: getaddrinfo ENOTFOUND api.openai.com\n    at GetAddrInfoReqWrap.onlookup (node:dns:107:26) node_modules/openai")
    assert s.language == "node" and "dns" in s.keywords


def test_429_split():
    quota = "Error code: 429 - {'error': {'message': 'You exceeded your current quota', 'type': 'insufficient_quota'}}"
    rate = "Error code: 429 - {'error': {'message': 'Rate limit reached for gpt-4o', 'code': 'rate_limit_exceeded'}}"
    assert apply_rules(quota, extract(quota)).category == Category.quota_insufficient
    assert apply_rules(rate, extract(rate)).category == Category.rate_limit


def test_ambiguous_model_message_has_no_rule():
    t = "Error code: 404 - The model `o3` does not exist or you do not have access to it. code model_not_found"
    assert apply_rules(t, extract(t)) is None


def test_rules_are_never_wrong_on_the_labeled_set():
    """Precision must be 100%: a rule that is ever wrong should not be a rule."""
    fired = wrong = 0
    for t in tickets():
        clean, _ = redact(t["text"])
        hit = apply_rules(clean, extract(clean))
        if hit:
            fired += 1
            if hit.category.value != t["category"]:
                wrong += 1
                print("WRONG", t["id"], hit.rule, hit.category.value, "expected", t["category"])
    assert wrong == 0
    assert fired >= 25   # and they should cover a good share of tickets
