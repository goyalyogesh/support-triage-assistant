---
id: rate_limit.requests_or_tokens
title: "Rate limit reached (429 rate_limit_exceeded)"
escalation: [none]
links:
  - https://platform.openai.com/docs/guides/rate-limits
  - https://platform.openai.com/settings/organization/limits
---

# Rate limit reached (429 rate_limit_exceeded)

## Symptoms

429 with code `rate_limit_exceeded` and a message naming RPM (requests per minute), TPM (tokens per minute) or RPD, with Limit / Used / Requested numbers.

## Fix steps

1. [rate_limit.requests_or_tokens#1] Retry with exponential backoff and jitter, and respect the `retry-after` / `x-ratelimit-reset-*` headers. The SDKs retry a couple of times by default; raise `max_retries` if needed.
2. [rate_limit.requests_or_tokens#2] Lower concurrency or spread requests out; a queue or token-bucket limiter in front of the API avoids bursts.
3. [rate_limit.requests_or_tokens#3] If the limit is TPM, reduce tokens per request: lower `max_completion_tokens`, trim prompts, or batch small requests.
4. [rate_limit.requests_or_tokens#4] Use the Batch API for work that doesn't need an immediate answer; it has separate, higher limits.
5. [rate_limit.requests_or_tokens#5] Check the current limits and usage tier in the organization limits page; limits rise automatically with tier.

## Reply guidance

Quote the limit type and numbers from the error. Make clear this is a speed limit, not a billing problem.
