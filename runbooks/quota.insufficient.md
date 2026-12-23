---
id: quota.insufficient
title: "Out of quota or credits (429 insufficient_quota)"
escalation: [billing]
links:
  - https://platform.openai.com/docs/guides/error-codes
  - https://platform.openai.com/settings/organization/billing/overview
  - https://platform.openai.com/settings/organization/limits
---

# Out of quota or credits (429 insufficient_quota)

## Symptoms

429 with `type`/`code` `insufficient_quota`, or "You exceeded your current quota, please check your plan and billing details".

## Fix steps

1. [quota.insufficient#1] Check the billing overview: credit balance, whether prepaid credits ran out or expired, and whether a payment method failed.
2. [quota.insufficient#2] Check the organization and project monthly budget or usage limits; a project budget can block requests even when the org has credit.
3. [quota.insufficient#3] After adding credit or raising a budget, wait a few minutes and retry. Make a new key only if it still fails.
4. [quota.insufficient#4] Retrying or backoff will NOT fix this error; handle it separately from `rate_limit_exceeded` in code and alert a human.

## Reply guidance

Be explicit that this is not a rate limit. Never promise credits or refunds; the billing team decides.
