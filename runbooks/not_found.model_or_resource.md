---
id: not_found.model_or_resource
title: "Model or resource not found (404)"
escalation: [none]
links:
  - https://platform.openai.com/docs/guides/error-codes
  - https://platform.openai.com/docs/models
  - https://platform.openai.com/docs/api-reference
---

# Model or resource not found (404)

## Symptoms

404 with code `model_not_found` or "does not exist" for a model, file, assistant, vector store or fine-tune id.

## Fix steps

1. [not_found.model_or_resource#1] Check the model name for typos and confirm it's listed in the models list (`client.models.list()`).
2. [not_found.model_or_resource#2] Check whether the model was deprecated or renamed, and move to its replacement.
3. [not_found.model_or_resource#3] For files, assistants, vector stores or fine-tunes: confirm the id exists in the same project as the API key; ids from another project return 404.
4. [not_found.model_or_resource#4] Check the base URL and path (for example a doubled `/v1/v1/`).

## Reply guidance

If the model name looks like a typo, suggest the likely correct name.
