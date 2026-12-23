import json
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


import pytest  # noqa: E402


@pytest.mark.parametrize("text, kind", [
    ("payload=\\n" + KEY, "api_key"),                       # literal backslash-n right before the key
    ("url?key%3D" + KEY, "api_key"),                       # percent-encoded '='
    ("OPENAI_API_KEY_" + KEY, "api_key"),                  # underscore right before the key
    ("Authorization: Basic dXNlcjpwYXNzd29yZDEyMw==", "basic_auth"),
    ('{"password": "hunter2hunter2"}', "secret_value"),
    ("DB_TOKEN=abcd1234efgh", "secret_value"),
    ("https://admin:s3cretpass@llm-gw.example.com/v1", "url_userinfo"),
    ("ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8", "github_token"),
    ("xoxb-1234567890-abcdefghij", "slack_token"),
    ("eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dBjftJeZ4CVPmB92K27uhbUJU1p1r_wW1gFWFOEjXk", "jwt"),
    ("-----BEGIN RSA PRIVATE KEY-----\nMIIEow\n-----END RSA PRIVATE KEY-----", "private_key"),
])
def test_redaction_covers_bypasses_and_more_secret_types(text, kind):
    out, counts = redact(text)
    assert kind in counts, (out, counts)
    assert find_secrets(out) == []


def test_safe_ids_are_not_redacted():
    text = "req_7f3a9c21b8e44d10 org-a1b2c3d4e5f6 proj_staging01 file-AbC123xyz max_tokens=4096 tokens per min (TPM)"
    assert redact(text) == (text, {})


@pytest.mark.parametrize("text, leaked", [
    ('{\\"api_key\\": \\"abc123def456\\"}', "abc123def456"),          # escaped JSON quotes
    ('password="my long pass phrase"', "my long pass phrase"),       # quoted value with spaces
    ("user_password: s3cr3tValue", "s3cr3tValue"),                   # prefix before the name
    ("SLACK=xoxb-1-2", "xoxb-1-2"),                                   # short token: backstop second pass removes it
])
def test_secret_values_in_odd_formats_are_removed(text, leaked):
    out, _ = redact(text)
    assert leaked not in out and find_secrets(out) == [], out


from triage.redact import RedactionError  # noqa: E402


@pytest.mark.parametrize("text, body", [
    ("github_pat_11ABCDEFG0123456789_abcdefghijklmnopqrstuvwxyz", "abcdefghijklmnopqrstuvwxyz"),   # whole token, not just prefix
    ("token is xoxp-1234-5678-abcdefSECRETtail", "SECRETtail"),
    ('DB_TOKEN="abcd1234efgh', "abcd1234efgh"),                                                  # unterminated quote
    ("password='hunter2hunter2\" trailing", "hunter2hunter2"),                                   # mismatched quotes
    ("https:/\\admin:pw123456@gw.example.com", "pw123456"),                                      # odd scheme slashes
])
def test_whole_secret_is_removed_not_just_a_prefix(text, body):
    out, _ = redact(text)
    assert body not in out, out


def test_damaged_key_header_never_leaks_the_body():
    """A mangled header is either redacted to the end of the text or refused, never partly sent."""
    try:
        out, _ = redact("----BEGIN PRIVATE KEY----- (dashes damaged)\nMIIEvQIBADANBgkqhkiG9w0BAQEFAASC")
    except RedactionError:
        return
    assert "MIIEvQIBADAN" not in out


def test_key_marker_outside_a_key_block_fails_closed():
    with pytest.raises(RedactionError):
        redact("my PRIVATE KEY is MIIEvQIBADANBgkqhkiG9w0BAQEFAASC")


def test_max_tokens_and_token_counts_are_not_secrets():
    text = "max_tokens=4096, max_completion_tokens: 2000, tokens per min (TPM): Limit 30000"
    assert redact(text) == (text, {})


@pytest.mark.parametrize("text", [
    "MIIEowIBAAKCAQEAsecretbase64line0000\nMIIEowIBAAKCAQEAsecretbase64line1111\n-----END RSA PRIVATE KEY-----",
    "MIIEowIBAAKCAQEAsecretbase64line0000\nshortlast==\n-----END PRIVATE KEY-----",          # short final line
    '"-----END PRIVATE KEY-----\\n"',                                                           # escaped/quoted fragment
])
def test_private_key_fragments_without_begin_fail_closed(text):
    with pytest.raises(RedactionError):
        redact(text)


@pytest.mark.parametrize("text, body", [
    ("https://:onlypassword@gw.example.com", "onlypassword"),                  # empty username
    ("https://user:pa\\ss123@gw", "ss123"),                                   # backslash in password, dotless host
    ("AWS_SECRET_ACCESS_KEY=wJalrXUtnFEMIK7MDENGbPxRfiCYEXAMPLEKEY", "wJalrXUtnFEMI"),
    ("secret_key: s3cr3t-value-here", "s3cr3t-value"),
    ('{"client_secret": "a\\"b\\"c-secret-tail"}', "secret-tail"),          # escaped quotes inside value
    ("passphrase = correct horse battery staple", "battery staple"),
    ("credentials: user=bob pass=Tr0ub4dor", "Tr0ub4dor"),
    ("vendor_x: Zq8vN2mP4kL7wR1tY6uI3oE9aS5dF0gHjK", "Zq8vN2mP4kL7wR1t"),        # unknown name: entropy layer
])
def test_more_secret_shapes_are_removed(text, body):
    out, _ = redact(text)
    assert body not in out, out


def test_entropy_layer_keeps_openai_ids_and_plain_text():
    text = ("req_7f3a9c21b8e44d10aa11bb22cc33dd44ee55 chatcmpl-AbC123dEf456GhI789jKl012MnO345 "
            "https://platform.openai.com/docs/guides/error-codes/api-errors")
    assert redact(text) == (text, {})


# --- Round 5: regex denial of service and exemption bypasses ---

import time

import pytest

from triage import grounding
from triage.extract import extract as _extract
from triage.redact import RedactionError


ADVERSARIAL = ["secret", "secret_", "secret-a", "a", "a.", "sk-", "sk-proj-", "a@", "http://a:", "token:",
               "password= ", "-----BEGIN ", "Bearer ", "eyJaaaaaaaaa.", "aA1_", "www.", "a.com.", "gpt-."]


@pytest.mark.parametrize("unit", ADVERSARIAL)
def test_regexes_stay_fast_on_max_size_adversarial_input(unit):
    # The API accepts 20,000 characters. "secret" * 3333 used to hang redact() for minutes.
    text = (unit * (20_000 // len(unit) + 1))[:20_000]
    start = time.perf_counter()
    try:
        redact(text)
    except RedactionError:
        pass
    _extract(text)
    grounding.URL.findall(text)
    grounding.bare_hosts(text)
    assert time.perf_counter() - start < 2.0


def test_safe_id_prefix_does_not_exempt_an_appended_secret():
    full_id = "req_AbC123xyZ9876543210QwErTy0987654321zz"
    assert redact(f"id {full_id} ok")[0] == f"id {full_id} ok"
    out, _ = redact("key req_x9Kq2LmN8pR4tV6wY1zA3bC5dE7fG0hJ-SECRETBODY end")
    assert "SECRETBODY" not in out


def test_value_after_name_or_slash_is_judged_on_its_own():
    out, _ = redact("cfg/aB3dE5gH7jK9mN1pQ3sT5vX7zA9cE1gI3kM5 x")
    assert "aB3dE5gH7jK9" not in out


def test_text_after_a_placeholder_on_a_secret_line_is_redacted():
    out, _ = redact("token=[REDACTED_API_KEY] realSecretValue123")
    assert "realSecretValue123" not in out
    assert redact("password: [REDACTED_SECRET_VALUE]") == ("password: [REDACTED_SECRET_VALUE]", {})


@pytest.mark.parametrize("line", ["secretkey=abc", "SECRET_ACCESS_KEY=abcd", "client_secret: zz", "secret_token: q1"])
def test_secret_name_variants_still_redacted(line):
    out, _ = redact(line)
    assert out.endswith("[REDACTED_SECRET_VALUE]")
    assert not find_secrets(out)


def test_aws_secret_key_with_slash_is_redacted():
    out, _ = redact("aws key wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY1 here")
    assert "bPxRfiCY" not in out and "wJalrXUtn" not in out


def test_api_paths_with_object_ids_are_kept():
    text = "GET /v1/files/file-AbC123xyZ987654321 failed"
    assert redact(text) == (text, {})


@pytest.mark.parametrize("text", ["password:\n  hunter2value", "token" + " " * 60 + "= abcd1234",
                                  'SecretString: "abc"', "secretValue=abc", "secrets: abc"])
def test_secret_values_on_next_line_wide_alignment_and_joined_names(text):
    out, _ = redact(text)
    assert not any(v in out for v in ("hunter2value", "abcd1234", '"abc"', "=abc", ": abc"))


@pytest.mark.parametrize("text", ["-xhttp://user:pass1@proxy:8080", "1https://user:pass1@host"])
def test_url_userinfo_after_glued_scheme(text):
    out, _ = redact(text)
    assert "pass1" not in out


def test_long_email_local_part_fails_closed_or_redacts():
    text = "mail " + "a" * 80 + "@example.com"
    try:
        out, _ = redact(text)
    except RedactionError:
        return
    assert "@example.com" not in out


ADVERSARIAL_2 = [":\\", ":\\a", ":/a:", "://a@", "a@", "://a:b@x/"]


@pytest.mark.parametrize("unit", ADVERSARIAL_2)
def test_userinfo_and_email_scans_stay_fast(unit):
    text = (unit * (20_000 // len(unit) + 1))[:20_000]
    start = time.perf_counter()
    try:
        redact(text)
    except RedactionError:
        pass
    find_secrets(text)
    assert time.perf_counter() - start < 2.0


def test_long_email_local_part_is_removed_entirely():
    local = "a" * 80
    out, _ = redact(f"mail {local}@example.com")
    assert "a" * 10 not in out and "example.com" not in out


@pytest.mark.parametrize("text", ["clone https://ghtoken123abc@github.com/x", "redis://:pw\\x@cache:6379",
                                  "proxy -xhttp://u:p@h:8080", "http://a@b:c@host/"])
def test_url_userinfo_without_colon_or_with_backslash_or_at(text):
    out, _ = redact(text)
    assert "[REDACTED_URL_USERINFO]" in out   # may merge with an overlapping email span (over-redaction)
    for frag in ("ghtoken123abc", "pw\\x", "u:p", "b:c"):
        assert frag not in out


@pytest.mark.parametrize("text", ["proxy:\\nhttp://admin:s3cret@db:5432", "https://https://user:s3cret@host"])
def test_separator_starting_inside_previous_authority_is_scanned(text):
    out, _ = redact(text)
    assert "s3cret" not in out


def test_backstop_detects_userinfo_independently():
    assert "url_userinfo" in find_secrets("x ftp://user:pw@host")
    assert "url_userinfo" not in find_secrets("x ftp://[REDACTED_URL_USERINFO]@host")


@pytest.mark.parametrize("text", [":" + "\\" * 19999, ":" + "/" * 19999, json.dumps(":" + "\\" * 19999)[:20000],
                                  "//a:" * 5000, "//a:/" * 4000])
def test_backstop_is_fast_on_slash_runs(text):
    start = time.perf_counter()
    find_secrets(text)
    try:
        redact(text)
    except RedactionError:
        pass
    assert time.perf_counter() - start < 0.2


@pytest.mark.parametrize("text", ["db postgres://admin:pa/ss@db", "redis://u:x/y/z@cache:6379/0"])
def test_password_with_slash_and_dotless_host_is_redacted(text):
    out, _ = redact(text)
    assert "pa/ss" not in out and "x/y/z" not in out
    assert "[REDACTED_URL_USERINFO]@" in out


def test_host_port_path_without_at_is_kept():
    text = "http://localhost:8000/v1/x"
    assert redact(text) == (text, {})


@pytest.mark.parametrize("text", ["postgres://admin@corp:pa/ss@db", "postgres://admin:1234/s3cret@db",
                                  "https://host:8080/users/a@b.example", "x://u:" + "p" * 600 + "/q@db",
                                  "amqp://u:p/a@b/c@rabbit"])
def test_everything_before_the_last_at_in_the_run_is_removed(text):
    out, _ = redact(text)
    assert "@" not in out.split("[REDACTED_URL_USERINFO]")[-1].removeprefix("@")
    for frag in ("admin", "pa/ss", "s3cret", "users/a", "ppppp", "p/a"):
        assert frag not in out


def test_backstop_flags_a_second_at_after_the_placeholder():
    assert "url_userinfo" in find_secrets("x://[REDACTED_URL_USERINFO]@corp:pw@db")


def test_password_starting_with_slash_is_redacted():
    out, _ = redact("u https://user:/s3cret@host")
    assert "s3cret" not in out


@pytest.mark.parametrize("text", ["conn //admin:s3cret@db", "dsn=\\\\u:pa/ss@localhost:5432", "x //u:pa/ss@localhost:5432"])
def test_scheme_relative_userinfo_is_redacted(text):
    out, _ = redact(text)
    assert "s3cret" not in out and "pa/ss" not in out


def test_backstop_flags_scheme_relative_userinfo():
    assert "url_userinfo" in find_secrets("//admin:s3cret@db")


@pytest.mark.parametrize("unit", ["/", "\\", "//a", "//a@", "a//"])
def test_scheme_relative_scans_stay_fast(unit):
    text = (unit * (20_000 // len(unit) + 1))[:20_000]
    start = time.perf_counter()
    find_secrets(text)
    try:
        redact(text)
    except RedactionError:
        pass
    assert time.perf_counter() - start < 0.2


def test_secret_assignment_with_at_inside_a_url_like_run():
    out, _ = redact("//password=P@ssw0rd123")
    assert "ssw0rd123" not in out
    out, _ = redact("//DB_TOKEN=ab@cdef tail")
    assert "cdef" not in out and "tail" not in out


PEM_BODY = "MIIBshort\nabc\nQ1w2E3r4\n"


@pytest.mark.parametrize("text", [f"private_key: -----BEGIN RSA PRIVATE KEY-----\n{PEM_BODY}-----END RSA PRIVATE KEY-----\nok",
                                  f"private_key: -----BEGIN PRIVATE KEY-----\n{PEM_BODY}"])
def test_pem_after_secret_name_is_removed_whole(text):
    out, _ = redact(text)
    for frag in ("MIIBshort", "abc", "Q1w2E3r4"):
        assert frag not in out


def test_url_credentials_and_secret_name_in_one_run():
    out, _ = redact("postgres://admin:hunter2/token=x@db")
    assert "hunter2" not in out and "admin" not in out


@pytest.mark.parametrize("text,secret", [("access_token: Bearer\nabcdefABCDEF123456", "abcdefABCDEF123456"),
                                         ("token: Basic\ndXNlcjpwYXNzd29yZA==", "dXNlcjpwYXNzd29yZA")])
def test_line_wrapped_bearer_and_basic_after_secret_name(text, secret):
    out, _ = redact(text)
    assert secret not in out


def test_nested_secret_names():
    out, _ = redact("credentials: password:\n  hunter2\nnext line ok")
    assert "hunter2" not in out and "next line ok" in out


@pytest.mark.parametrize("header", ["----BEGIN RSA PRIVATE KEY----", "-----BEGIN PGP PRIVATE KEY BLOCK-----",
                                    "-----BEGIN  RSA PRIVATE KEY-----"])
def test_damaged_or_pgp_key_header_after_a_name_never_leaks_the_body(header):
    text = f"private_key: {header}\nMIIBshort\nQ1w2E3r4\n"
    try:
        out, _ = redact(text)
    except RedactionError:
        return
    assert "MIIBshort" not in out and "Q1w2E3r4" not in out


def test_basic_auth_with_a_jwt_is_removed_whole():
    jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.c2lnbmF0dXJlX2hlcmU"
    out, _ = redact(f"Authorization: Basic {jwt}")
    assert "eyJzdWIiOiIxMjM0NTY3ODkwIn0" not in out and "c2lnbmF0dXJl" not in out
