---
id: bad_request.invalid_params
title: "Invalid request parameters (400 invalid_request_error)"
escalation: [none]
links:
  - https://platform.openai.com/docs/guides/error-codes
  - https://platform.openai.com/docs/api-reference
---

# Invalid request parameters (400 invalid_request_error)

## Symptoms

400 such as "Unrecognized request argument", "Unsupported parameter", invalid `response_format` / JSON schema, malformed JSON body, or invalid message roles.

## Fix steps

1. [bad_request.invalid_params#1] Read the `param` and `message` fields: they name the exact field that's wrong. Compare with the API reference for this endpoint and model.
2. [bad_request.invalid_params#2] Some models don't accept some parameters (for example `max_tokens` vs `max_completion_tokens`, or `temperature` on reasoning models); use the one the error suggests.
3. [bad_request.invalid_params#3] Validate JSON schemas for structured outputs: every property listed in `required`, `additionalProperties: false`, and only supported keywords.
4. [bad_request.invalid_params#4] Upgrade the SDK: older versions may send fields the API no longer accepts or lack new ones.

## Reply guidance

Quote the offending parameter and give the corrected snippet if it's obvious.
