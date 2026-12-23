"""Deterministic offline backend for tests and demos. It reads the rule hint and the runbooks from
the prompt and answers like a well-behaved model would. A custom responder can simulate bad answers."""
from __future__ import annotations

import json
import re
from collections.abc import Callable


class FakeBackend:
    name = "fake"

    def __init__(self, responder: Callable[[str, dict], dict] | None = None):
        self.responder = responder
        self.calls: list[tuple[str, str]] = []

    def raw(self, system: str, user_data: str, schema: dict, model: str) -> tuple[dict, dict]:
        self.calls.append((system, user_data))
        data = json.loads(user_data)
        if self.responder:
            return self.responder(system, data), {}
        status = (data.get("signals") or {}).get("status") or 0
        cat = (data.get("forced_category") or (data.get("rule_hint") or {}).get("category")
               or ("server.transient" if status >= 500 else "needs_info"))
        m = re.search(rf"=== RUNBOOK {re.escape(cat)} \(allowed escalation: ([\w, ]+); links: ([^)]*)\)", system)
        esc = m.group(1).split(", ")[0] if m else "needs_info"
        steps = re.findall(rf"\[({re.escape(cat)}#\d+)\]\s+(.+)", system)[:2]
        quote = data["ticket"].strip().splitlines()[0][:60] if data["ticket"].strip() else ""
        return {
            "category": cat, "confidence": 0.9 if cat != "needs_info" else 0.4,
            "evidence": [quote] if quote else [], "root_cause": f"Likely {cat}.",
            "fix_steps": [{"step_id": sid, "text": txt} for sid, txt in steps],
            "escalation": esc, "escalation_reason": "default for category",
            "questions_for_customer": [],
            "reply": "Hi,\n\nThanks for reaching out. " + " ".join(t for _, t in steps) + "\n\nBest,\nSupport",
        }, {}
