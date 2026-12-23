---
id: permission.model_access
title: "No access to model, or region not supported (403)"
escalation: [none, billing]
links:
  - https://platform.openai.com/docs/guides/error-codes
  - https://platform.openai.com/docs/models
  - https://platform.openai.com/settings/organization/limits
---

# No access to model, or region not supported (403)

## Symptoms

403 or 404 saying the project "does not have access to model", `unsupported_country_region_territory`, or a model that needs a higher usage tier or verification.

## Fix steps

1. [permission.model_access#1] Check the project's model allowlist in the project's limits settings; an admin may have restricted which models it can call.
2. [permission.model_access#2] Check whether the model requires a higher usage tier or organization verification, and what tier the org is on.
3. [permission.model_access#3] Use a model the project already has access to while access is sorted out.
4. [permission.model_access#4] For region errors, confirm the request comes from a supported country; VPNs and cloud regions can change the apparent location.

## Reply guidance

If access depends on billing tier, set escalation to billing.
