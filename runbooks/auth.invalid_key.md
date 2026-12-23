---
id: auth.invalid_key
title: "Invalid or missing API key (401 invalid_api_key)"
escalation: [none]
links:
  - https://platform.openai.com/docs/guides/error-codes
  - https://platform.openai.com/api-keys
---

# Invalid or missing API key (401 invalid_api_key)

## Symptoms

HTTP 401, code `invalid_api_key`, `AuthenticationError`, "Incorrect API key provided", or "You didn't provide an API key".

## Fix steps

1. [auth.invalid_key#1] Confirm the key the app actually sends: print the last 4 characters at startup and compare with the key list. A stale `OPENAI_API_KEY` in the shell, `.env` or CI secrets often shadows the new one.
2. [auth.invalid_key#2] Check the key wasn't revoked or deleted, and that it belongs to the project the app should use. Create a new key if unsure.
3. [auth.invalid_key#3] Make sure the header is exactly `Authorization: Bearer <key>` with no quotes, spaces or newline characters copied in.
4. [auth.invalid_key#4] If the key was ever pasted in a ticket, chat, log or repo, revoke it and create a new one.

## Reply guidance

Never repeat the key back, even partly beyond what the customer showed. If the ticket contains a full key, tell them to rotate it.
