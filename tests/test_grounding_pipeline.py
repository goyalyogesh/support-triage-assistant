import pytest

from triage.batch import find_incident, triage_batch
from triage.grounding import check
from triage.llm.base import LLM
from triage.llm.fake import FakeBackend
from triage.models import Category, Escalation, FixStep, TriageOut
from triage.pipeline import triage
from triage.runbooks import load

BOOKS = load()
QUOTA = "openai.RateLimitError: Error code: 429 - {'error': {'message': 'You exceeded your current quota', 'type': 'insufficient_quota'}}"


def out(**kw):
    base = dict(category=Category.quota_insufficient, confidence=0.9, evidence=["You exceeded your current quota"],
                root_cause="Out of credit.", fix_steps=[FixStep(step_id="quota.insufficient#1", text="Check billing.")],
                escalation=Escalation.billing, escalation_reason="billing", questions_for_customer=[],
                reply="Hi, please check https://platform.openai.com/settings/organization/billing/overview. OpenAI Support")
    return TriageOut(**{**base, **kw})


def test_every_category_has_a_runbook_with_steps():
    assert set(BOOKS) == set(Category)
    for rb in BOOKS.values():
        assert len(rb.steps) >= 3 and all(sid.startswith(rb.id.value + "#") for sid in rb.steps)
        assert rb.links and all(l.startswith("https://") for l in rb.links)


def test_good_answer_passes():
    assert check(out(), BOOKS, QUOTA, None) == []


@pytest.mark.parametrize("kw, problem", [
    ({"fix_steps": [FixStep(step_id="rate_limit.requests_or_tokens#1", text="back off")]}, "is not a step of runbook"),
    ({"reply": "See https://evil.example/fix. OpenAI Support"}, "link not in runbook"),
    ({"reply": "We will refund you. OpenAI Support"}, "promise"),
    ({"reply": "Your key sk-proj-FAKE0example0key0for0tests0only0abc123xyz is wrong"}, "secrets"),
    ({"evidence": ["a quote that is not there"]}, "quote not found"),
    ({"escalation": Escalation.none}, "not allowed"),
])
def test_bad_answers_are_caught(kw, problem):
    assert any(problem in p for p in check(out(**kw), BOOKS, QUOTA, None))


def test_rule_disagreement_is_a_problem():
    from triage.extract import extract
    from triage.rules import apply_rules
    rule = apply_rules(QUOTA, extract(QUOTA))
    bad = out(category=Category.rate_limit, escalation=Escalation.none,
              fix_steps=[FixStep(step_id="rate_limit.requests_or_tokens#1", text="Back off.")], reply="Back off. OpenAI Support")
    assert any("rule 'quota_code'" in p for p in check(bad, BOOKS, QUOTA, rule))


def test_pipeline_end_to_end_with_fake_model_and_no_secret_sent():
    fake = FakeBackend()
    r = triage(QUOTA + "\nmy key sk-proj-FAKE0example0key0for0tests0only0abc123xyz, me@example.com", LLM(fake))
    assert r.out.category == Category.quota_insufficient and r.out.escalation == Escalation.billing
    assert r.grounding_problems == [] and not r.needs_review and r.attempts == 1
    assert r.redactions == {"api_key": 1, "email": 1} and any("rotate" in f for f in r.flags)
    sent = " ".join(sys + user for sys, user in fake.calls)
    assert "FAKE0example0key" not in sent and "me@example.com" not in sent


def test_pipeline_retries_once_with_feedback_then_flags_review():
    seen = []

    def bad_then_good(system, data):
        seen.append(data)
        wrong = {"category": "rate_limit.requests_or_tokens", "escalation": "none",
                 "fix_steps": [{"step_id": "rate_limit.requests_or_tokens#1", "text": "Back off."}]}
        good = {"category": "quota.insufficient", "escalation": "billing",
                "fix_steps": [{"step_id": "quota.insufficient#1", "text": "Check billing."}]}
        common = {"confidence": 0.8, "evidence": [], "root_cause": "x", "escalation_reason": "x",
                  "questions_for_customer": [], "reply": "Hi. OpenAI Support"}
        return {**common, **(wrong if len(seen) == 1 else good)}

    r = triage(QUOTA, LLM(FakeBackend(bad_then_good)))
    assert r.attempts == 2 and r.grounding_problems == [] and r.out.category == Category.quota_insufficient
    assert "previous_answer_problems" in seen[1]

    always_wrong = lambda s, d: {**bad_then_good(s, d), "category": "rate_limit.requests_or_tokens", "escalation": "none",
                                 "fix_steps": [{"step_id": "rate_limit.requests_or_tokens#1", "text": "Back off."}]}
    r = triage(QUOTA, LLM(FakeBackend(always_wrong)))
    assert r.needs_review and r.grounding_problems


def test_incident_detection_by_time_window():
    t = ["2026-12-21T09:0{}:00Z Error code: 500 - {{'error': {{'type': 'server_error'}}}}".format(i) for i in (1, 4, 9)]
    lone = "2026-12-21T15:00:00Z Error code: 500 server_error"

    def server(system, data):  # fake model that calls every 5xx transient
        return {"category": data.get("forced_category") or "server.transient", "confidence": 0.8, "evidence": [],
                "root_cause": "x", "fix_steps": [{"step_id": (data.get("forced_category") or "server.transient") + "#1", "text": "x"}],
                "escalation": "incident" if data.get("forced_category") else "none", "escalation_reason": "x",
                "questions_for_customer": [], "reply": "Hi. OpenAI Support"}

    results, incident = triage_batch([(str(i), x) for i, x in enumerate(t + [lone])], LLM(FakeBackend(server)), workers=1)
    assert incident == [0, 1, 2]
    assert all(results[i].out.category == Category.server_outage and results[i].out.escalation == Escalation.incident for i in incident)
    assert results[3].out.category == Category.server_transient
    assert find_incident(results[3:]) == []


def test_claude_cli_waits_for_a_missing_binary(monkeypatch):
    """Claude Code replaces its binary while updating; a brief absence must not fail the ticket."""
    import json as _json
    import subprocess
    from triage.llm import claude_cli
    seen = iter([None, None, "/bin/claude"])
    monkeypatch.setattr(claude_cli.shutil, "which", lambda _n: next(seen))
    monkeypatch.setattr(claude_cli.time, "sleep", lambda _s: None)
    monkeypatch.setattr(claude_cli.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(
        cmd, 0, _json.dumps({"structured_output": {"ok": True}}), ""))
    out, _ = claude_cli.ClaudeCLI().raw("sys", "{}", {}, "haiku")
    assert out == {"ok": True}


def test_claude_cli_never_passes_tools_or_api_key(monkeypatch):
    import json as _json
    import subprocess
    from triage.llm import claude_cli
    monkeypatch.setenv("ANTHROPIC_API_KEY", "should-not-be-used")
    got = {}

    def fake_run(cmd, **kw):
        got.update(cmd=cmd, env=kw["env"], input=kw["input"])
        return subprocess.CompletedProcess(cmd, 0, _json.dumps({"structured_output": {}}), "")
    monkeypatch.setattr(claude_cli.subprocess, "run", fake_run)
    claude_cli.ClaudeCLI(binary="/bin/claude").raw("sys", '{"ticket": "x"}', {}, "sonnet")
    cmd = got["cmd"]
    assert cmd[cmd.index("--tools") + 1] == "" and cmd[cmd.index("--setting-sources") + 1] == ""
    assert "--strict-mcp-config" in cmd and "--disable-slash-commands" in cmd and cmd[cmd.index("--system-prompt") + 1].startswith("sys")
    assert "ANTHROPIC_API_KEY" not in got["env"] and got["input"] == '{"ticket": "x"}'


@pytest.mark.parametrize("kw, problem", [
    ({"reply": "See HTTPS://EVIL.example/fix. OpenAI Support"}, "link not in runbook"),
    ({"reply": "Visit www.evil-support.com for help. OpenAI Support"}, "unexpected domain"),
    ({"reply": "Go to openai-billing-help.xyz now. OpenAI Support"}, "unexpected domain"),
    ({"reply": "We confirm you will receive a $500 service credit. OpenAI Support"}, "promise"),
    ({"reply": "We'll add a courtesy credit to your account. OpenAI Support"}, "promise"),
    ({"reply": "Your balance will be credited to your account. OpenAI Support"}, "promise"),
    ({"reply": "We are refunding the charge. OpenAI Support"}, "promise"),
    ({"root_cause": "Out of credit; we will issue a refund."}, "root_cause: makes a promise"),
    ({"escalation_reason": "see https://evil.example"}, "escalation_reason: link"),
    ({"questions_for_customer": ["Email it to support@evil.example"]}, "questions[0]"),
    ({"fix_steps": [FixStep(step_id="quota.insufficient#1", text="Use key sk-proj-FAKE0example0key0for0tests0only0abc123xyz")]},
     "fix_steps[0]: contains secrets"),
])
def test_checks_cover_bypasses_and_every_text_field(kw, problem):
    assert any(problem in p for p in check(out(**kw), BOOKS, QUOTA, None)), check(out(**kw), BOOKS, QUOTA, None)


@pytest.mark.parametrize("reply", [
    "Check your credit balance and whether prepaid credits expired. OpenAI Support",
    "After adding credit or raising a budget, wait a few minutes and retry. OpenAI Support",
    "We recommend adding credit before retrying. OpenAI Support",
    "You mentioned you added $5 credit; access to o3 may depend on tier. OpenAI Support",
    "Run curl https://api.openai.com/v1/models to test, see https://status.openai.com and help.openai.com. OpenAI Support",
    "Open app/main.py and the .env file; asyncio.gather and client.models.list() help. OpenAI Support",
])
def test_normal_replies_are_not_flagged(reply):
    assert check(out(reply=reply), BOOKS, QUOTA, None) == []


def test_result_shows_original_runbook_text_for_each_step():
    r = triage(QUOTA, LLM(FakeBackend()))
    assert r.step_sources and all(sid.startswith("quota.insufficient#") for sid in r.step_sources)


@pytest.mark.parametrize("link, why", [
    ("https://platform.openai.com@evil.example/x", "userinfo"),
    ("https://evil.example\\@platform.openai.com/docs", "backslashes"),
    ("https://platform.openai.com:8443/docs/guides/error-codes", "non-default port"),
    ("http://status.openai.com", "plain https"),
    ("//evil.example/fix", "plain https"),
    ("https://api.openai.com.evil.example/v1/models", "not in runbook"),
    ("https://platform.openai.com/docs/guides/error-codes?next=https%3A%2F%2Fevil.example", "not in runbook"),
    ("https://[::1/docs", "malformed"),
    ('https://platform.openai.com/docs/guides/error-codes"@evil.example', "not in runbook"),   # '@' after a quote is path, still rejected
])
def test_link_tricks_fail_closed(link, why):
    probs = check(out(reply=f"See {link} please. OpenAI Support"), BOOKS, QUOTA, None)
    assert any(why in p for p in probs), probs


def test_www_hosts_are_flagged_whatever_the_ending():
    assert any("unexpected domain" in p for p in check(out(reply="Visit www.evil.blog now"), BOOKS, QUOTA, None))


def test_allowed_links_still_pass():
    reply = ("See https://platform.openai.com/docs/guides/error-codes, https://status.openai.com/ and "
             "curl https://api.openai.com/v1/models. OpenAI Support")
    assert check(out(reply=reply), BOOKS, QUOTA, None) == []


def test_one_failing_ticket_does_not_sink_the_batch():
    def flaky(system, data):
        if "boom" in data["ticket"]:
            raise ValueError("model exploded")
        return FakeBackend().raw(system, __import__("json").dumps(data), {}, "x")[0]
    results, _ = triage_batch([("1", QUOTA), ("2", "boom")], LLM(FakeBackend(flaky)), workers=1)
    assert results[0].out.category == Category.quota_insufficient and not results[0].needs_review
    assert results[1].needs_review and "triage failed" in results[1].grounding_problems[0]


@pytest.mark.parametrize("link", ["https:/evil.com/x", "https:\\\\evil.blog", "https:/\\evil.blog", "\\\\evil.blog\\x",
                                  "HTTPS:///evil.blog", "javascript://%0aalert(1)"])
def test_browser_style_link_variants_are_rejected(link):
    probs = check(out(reply=f"Go to {link} now. OpenAI Support"), BOOKS, QUOTA, None)
    assert any("link" in p for p in probs), probs


def test_api_rejects_unredactable_ticket_without_calling_model():
    from fastapi.testclient import TestClient
    from triage.api import app
    r = TestClient(app, base_url="http://127.0.0.1:8770").post(
        "/api/triage", json={"text": "----BEGIN PRIVATE KEY----- broken\nMIIEvQIBADANBgkqhkiG9w0BAQEFAASC"})
    assert r.status_code == 422


def test_batch_withholds_unredactable_ticket():
    results, _ = triage_batch([("1", QUOTA), ("2", "----BEGIN PRIVATE KEY----- broken\nabc")], LLM(FakeBackend()), workers=1)
    assert results[1].needs_review and "withheld" in results[1].redacted_text


@pytest.mark.parametrize("reply", ["Go to _https://evil.blog now", "访问https://evil.blog", "Use https:evil.blog",
                                   "See x//evil.blog/a", "Visit 访问evil.com now", "Visit _evil.com now"])
def test_links_and_hosts_without_word_boundaries_are_caught(reply):
    assert check(out(reply=reply + ". OpenAI Support"), BOOKS, QUOTA, None), reply


@pytest.mark.parametrize("text", ["访问evil.com获取", "see _evil.com_ now", "→evil.com←", "go to evil.com."])
def test_bare_domain_found_next_to_non_ascii_or_underscore(text):
    from triage.grounding import bare_hosts
    assert "evil.com" in bare_hosts(text)


@pytest.mark.parametrize("text", ["see " + "a" * 64 + ".evil.com", "go " + "a." * 12 + "evil.com", "visit www.evil"])
def test_bare_domain_has_no_length_or_label_limit(text):
    from triage.grounding import bare_hosts
    assert bare_hosts(text)


@pytest.mark.parametrize("text", ["see -https:/evil.blog", "or 1.https:/evil.blog", "x-ftp://evil.blog"])
def test_glued_scheme_is_still_a_link(text):
    from triage.grounding import URL
    assert URL.findall(text)


@pytest.mark.parametrize("text", ["read evil.com.Then retry", "see evil.com.x now", "www.evil.com.zz"])
def test_domain_hidden_mid_run_is_found(text):
    from triage.grounding import bare_hosts
    assert "evil.com" in [h.removeprefix("www.") for h in bare_hosts(text)]


def test_bare_hosts_output_is_bounded_on_long_runs():
    from triage.grounding import MAX_HOSTS_PER_RUN, bare_hosts
    hosts = bare_hosts("a" + ".com" * 5000)
    assert len(hosts) == MAX_HOSTS_PER_RUN and all(len(h) <= 253 for h in hosts)
