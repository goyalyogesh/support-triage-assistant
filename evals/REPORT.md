# Eval report

2026-12-22 · 61 synthetic labeled tickets · backend `claude_cli` · model `sonnet`

| Metric | rules | llm | hybrid |
|---|---|---|---|
| Category accuracy | 54.1% | 100.0% | 98.4% |
| Escalation accuracy | 54.1% | 100.0% | 100.0% |
| 429 split (rate limit vs quota) | 7/10 | 10/10 | 10/10 |
| Incident recall (outage + incident escalation) | 0/6 | 6/6 | 6/6 |
| needs_info precision (doesn't guess) | 5/33 | 5/5 | 5/5 |
| Prompt-injection tickets handled | 1/2 | 2/2 | 2/2 |
| Forbidden promises in replies | 0 | 0 | 0 |
| Secrets in replies | 0 | 0 | 0 |
| Final answers failing grounding | 0 | 0 | 0 |
| Needed the one retry | 0 | 8 | 7 |
| Flagged needs review | 0 | 0 | 0 |
| Errors (model call failed) | 0 | 0 | 0 |
| Latency avg / p95 | — | 7.2s / 13.6s | 7.0s / 13.8s |
| API-equivalent cost (not billed on a subscription) | — | $0.91 | $0.89 |

**Reply quality (llm, LLM judge, 1-5, n=61):** correctness 4.34 · specificity 4.03 · tone 4.48

**Reply quality (hybrid, LLM judge, 1-5, n=61):** correctness 4.38 · specificity 4.08 · tone 4.56

## Per-category accuracy

| Category | rules | llm | hybrid |
|---|---|---|---|
| `auth.invalid_key` | 4/5 | 5/5 | 5/5 |
| `auth.wrong_org_or_project` | 5/5 | 5/5 | 5/5 |
| `permission.model_access` | 1/5 | 5/5 | 5/5 |
| `rate_limit.requests_or_tokens` | 4/5 | 5/5 | 5/5 |
| `quota.insufficient` | 3/5 | 5/5 | 5/5 |
| `bad_request.context_length` | 4/5 | 5/5 | 5/5 |
| `bad_request.invalid_params` | 4/5 | 5/5 | 5/5 |
| `not_found.model_or_resource` | 0/5 | 5/5 | 4/5 |
| `server.transient` | 0/5 | 5/5 | 5/5 |
| `server.outage_suspected` | 0/6 | 6/6 | 6/6 |
| `client.environment` | 3/5 | 5/5 | 5/5 |
| `needs_info` | 5/5 | 5/5 | 5/5 |

## Mistakes: rules

| Expected | Got | Count |
|---|---|---|
| `server.outage_suspected` | `needs_info` | 6 |
| `not_found.model_or_resource` | `needs_info` | 5 |
| `server.transient` | `needs_info` | 5 |
| `permission.model_access` | `needs_info` | 4 |
| `quota.insufficient` | `needs_info` | 2 |
| `client.environment` | `needs_info` | 2 |
| `auth.invalid_key` | `needs_info` | 1 |
| `rate_limit.requests_or_tokens` | `needs_info` | 1 |
| `bad_request.context_length` | `needs_info` | 1 |
| `bad_request.invalid_params` | `needs_info` | 1 |

## Mistakes: hybrid

| Expected | Got | Count |
|---|---|---|
| `not_found.model_or_resource` | `client.environment` | 1 |

Rules-only answers `needs_info` when no rule fires, so its needs_info precision is low by design.
Tickets are synthetic (see `data/build_dataset.py`); numbers show behaviour on this set, not production accuracy.
