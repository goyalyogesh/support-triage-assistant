---
id: bad_request.context_length
title: "Context length exceeded (400 context_length_exceeded)"
escalation: [none]
links:
  - https://platform.openai.com/docs/guides/error-codes
  - https://platform.openai.com/docs/models
  - https://platform.openai.com/tokenizer
---

# Context length exceeded (400 context_length_exceeded)

## Symptoms

400 with "maximum context length is N tokens" and the number of tokens the request produced.

## Fix steps

1. [bad_request.context_length#1] Count tokens before sending (tiktoken or the tokenizer) and keep prompt + `max_completion_tokens` under the model's context window.
2. [bad_request.context_length#2] Trim conversation history: keep the system prompt and recent turns, summarize or drop older ones.
3. [bad_request.context_length#3] For long documents, chunk them and retrieve only relevant chunks instead of sending the whole text.
4. [bad_request.context_length#4] If the content truly needs more room, switch to a model with a larger context window.

## Reply guidance

Quote the limit and the actual token count from the error.
