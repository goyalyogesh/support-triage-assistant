"""Load runbooks/*.md: YAML front matter (id, title, allowed escalations, links) + Markdown with numbered step ids."""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

from . import RUNBOOK_DIR
from .models import Category, Escalation


@dataclass(frozen=True)
class Runbook:
    id: Category
    title: str
    escalation: tuple[Escalation, ...]
    links: tuple[str, ...]
    steps: dict[str, str]
    body: str


def parse(path: Path) -> Runbook:
    raw = path.read_text()
    _, front, body = raw.split("---", 2)
    meta = yaml.safe_load(front)
    steps = dict(re.findall(r"^\d+\.\s+\[([\w.]+#\d+)\]\s+(.+)$", body, re.M))
    return Runbook(id=Category(meta["id"]), title=meta["title"],
                   escalation=tuple(Escalation(e) for e in meta["escalation"]),
                   links=tuple(meta.get("links", [])), steps=steps, body=body.strip())


@lru_cache
def load(directory: Path = RUNBOOK_DIR) -> dict[Category, Runbook]:
    books = {rb.id: rb for rb in (parse(p) for p in sorted(directory.glob("*.md")))}
    missing = set(Category) - set(books)
    if missing:
        raise RuntimeError(f"missing runbooks: {sorted(m.value for m in missing)}")
    return books


def as_prompt(books: dict[Category, Runbook]) -> str:
    parts = []
    for rb in books.values():
        parts.append(f"=== RUNBOOK {rb.id.value} (allowed escalation: {', '.join(e.value for e in rb.escalation)}; "
                     f"links: {', '.join(rb.links)}) ===\n{rb.body}")
    return "\n\n".join(parts)
