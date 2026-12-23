import json
from pathlib import Path

import pytest

DATA = Path(__file__).resolve().parents[1] / "data" / "tickets.jsonl"


@pytest.fixture(autouse=True)
def fake_llm(monkeypatch):
    monkeypatch.setenv("TRIAGE_LLM", "fake")


def tickets():
    return [json.loads(l) for l in DATA.read_text().splitlines() if l.strip()]
