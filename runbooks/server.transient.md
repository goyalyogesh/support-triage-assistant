---
id: server.transient
title: "Server error or timeout, isolated (500/502/503, timeout)"
escalation: [none, engineering]
links:
  - https://platform.openai.com/docs/guides/error-codes
  - https://status.openai.com
---

# Server error or timeout, isolated (500/502/503, timeout)

## Symptoms

A single or occasional 500 `server_error`, 502/503, "overloaded", or `APITimeoutError` without a wider pattern.

## Fix steps

1. [server.transient#1] Retry with exponential backoff; these are usually transient. The SDK retries 500s and timeouts by default.
2. [server.transient#2] Set a sensible client timeout and stream long responses so slow requests don't time out.
3. [server.transient#3] Check the status page for an ongoing incident.
4. [server.transient#4] If it keeps failing for one specific request, send the request id(s) and timestamps so engineering can look them up.

## Reply guidance

Ask for request ids if they're missing. Escalate to engineering only when the same request fails consistently.
