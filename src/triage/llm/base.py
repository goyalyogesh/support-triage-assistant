"""Pluggable LLM interface: complete(system, untrusted_data, schema) -> validated pydantic object."""
from __future__ import annotations

import json
import os
import time
from typing import Protocol, TypeVar

from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)


class LLMError(RuntimeError):
    pass


class Backend(Protocol):
    name: str

    def raw(self, system: str, user_data: str, schema: dict, model: str) -> tuple[dict, dict]:
        """Return (structured_output, metadata). Must not give the model any tools."""


class LLM:
    """Wraps a backend with schema validation, one retry on malformed output, and timing."""

    def __init__(self, backend: Backend, model: str = "sonnet"):
        self.backend = backend
        self.model = model
        self.last_meta: dict = {}

    def complete(self, system: str, user_data: str, out: type[T]) -> T:
        return self.complete_meta(system, user_data, out)[0]

    def complete_meta(self, system: str, user_data: str, out: type[T]) -> tuple[T, dict]:
        """Like complete(), but also returns this call's metadata (thread-safe, unlike last_meta)."""
        schema = out.model_json_schema()
        err: Exception | None = None
        for _ in range(2):
            t0 = time.monotonic()
            try:
                data, meta = self.backend.raw(system, user_data, schema, self.model)
                obj = out.model_validate(data)
                self.last_meta = {**meta, "latency_ms": int((time.monotonic() - t0) * 1000)}
                return obj, self.last_meta
            except (LLMError, ValidationError, json.JSONDecodeError) as e:
                err = e
        raise LLMError(f"{self.backend.name} failed after retry: {err}")


def get_llm(backend: str | None = None, model: str | None = None) -> LLM:
    name = backend or os.environ.get("TRIAGE_LLM", "claude_cli")
    model = model or os.environ.get("TRIAGE_MODEL", "sonnet")
    if name == "claude_cli":
        from .claude_cli import ClaudeCLI
        return LLM(ClaudeCLI(), model)
    if name == "fake":
        from .fake import FakeBackend
        return LLM(FakeBackend(), model)
    raise ValueError(f"unknown LLM backend: {name} (use claude_cli or fake)")
