---
id: needs_info
title: "Not enough information to diagnose"
escalation: [needs_info]
links:
  - https://status.openai.com
---

# Not enough information to diagnose

## Symptoms

Vague reports ("it's not working", "errors sometimes") without a status code, error message or request id.

## Fix steps

1. [needs_info#1] Ask for the full error message and HTTP status code, copied as text.
2. [needs_info#2] Ask for one or more request ids (the `x-request-id` response header or `_request_id` on SDK responses) and approximate timestamps with timezone.
3. [needs_info#3] Ask for the endpoint, model, SDK name and version, and roughly how often it happens.
4. [needs_info#4] Ask them NOT to paste their API key; if it's already in the ticket, tell them to rotate it.

## Reply guidance

Don't guess a cause. Keep it short and friendly.
