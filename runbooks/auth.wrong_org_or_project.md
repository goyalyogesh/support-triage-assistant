---
id: auth.wrong_org_or_project
title: "Organization or project mismatch (401/403)"
escalation: [none]
links:
  - https://platform.openai.com/docs/guides/error-codes
  - https://platform.openai.com/api-keys
---

# Organization or project mismatch (401/403)

## Symptoms

Messages about the `OpenAI-Organization` or `OpenAI-Project` header not matching the key, "No such organization", or "You must be a member of an organization".

## Fix steps

1. [auth.wrong_org_or_project#1] Remove the `OpenAI-Organization` / `OpenAI-Project` headers (or `organization=` / `project=` client arguments) and retry. A project key already identifies its project.
2. [auth.wrong_org_or_project#2] If the headers are needed, copy the org and project ids from the dashboard settings and check they match the key's project.
3. [auth.wrong_org_or_project#3] Confirm the user or service account is still a member of the organization and project.

## Reply guidance

Explain which id is mismatched if the error says so.
