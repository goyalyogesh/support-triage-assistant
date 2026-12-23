---
id: client.environment
title: "Problem in the customer's environment (SSL, proxy, DNS, SDK version)"
escalation: [none]
links:
  - https://platform.openai.com/docs/api-reference
  - https://github.com/openai/openai-python/discussions/742
---

# Problem in the customer's environment (SSL, proxy, DNS, SDK version)

## Symptoms

`APIConnectionError` with SSL `CERTIFICATE_VERIFY_FAILED`, proxy 407, `ENOTFOUND`/`getaddrinfo` DNS failures, or SDK errors like `openai.ChatCompletion` not supported in `openai>=1.0.0`.

## Fix steps

1. [client.environment#1] For SSL errors behind a corporate proxy: install the corporate root CA in the trust store, or point the HTTP client at the CA bundle. Don't disable verification.
2. [client.environment#2] For proxy or DNS errors: test `curl https://api.openai.com/v1/models -H "Authorization: Bearer $OPENAI_API_KEY"` from the same machine and check proxy settings and firewall rules.
3. [client.environment#3] For SDK errors: check the installed version (`pip show openai`). Code written for `openai<1.0` must be migrated (`client = OpenAI()`, `client.chat.completions.create`), or pin the old version temporarily.
4. [client.environment#4] Check the base URL: custom gateways or wrong `base_url` values cause connection and 404 errors.

## Reply guidance

Be clear the API itself is fine; the fix is on their side, and say exactly where.
