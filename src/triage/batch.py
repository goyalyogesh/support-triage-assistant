"""Triage a queue of tickets and detect suspected incidents: several server errors close together in time."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

from .llm.base import LLM
from .models import Category, Escalation, TriageResult
from .pipeline import error_result, triage

SERVER = {Category.server_transient, Category.server_outage}
MIN_TICKETS = 3
WINDOW = timedelta(minutes=15)


def _first_time(r: TriageResult) -> datetime | None:
    for ts in r.signals.timestamps:
        try:
            return datetime.fromisoformat(ts.replace("Z", "+00:00").replace(" ", "T")).replace(tzinfo=None)
        except ValueError:
            continue
    return None


def find_incident(results: list[TriageResult]) -> list[int]:
    """Indexes of server-error tickets that form a cluster of >= MIN_TICKETS within WINDOW.
    Tickets without timestamps count as 'now' (same queue), which is what a live queue looks like."""
    server = [(i, _first_time(r)) for i, r in enumerate(results) if r.out.category in SERVER]
    if len(server) < MIN_TICKETS:
        return []
    timed = sorted((t, i) for i, t in server if t)
    untimed = [i for i, t in server if not t]
    best: list[int] = []
    for a in range(len(timed)):
        group = [i for t, i in timed if timedelta(0) <= t - timed[a][0] <= WINDOW]
        best = max(best, group, key=len)
    if len(best) >= MIN_TICKETS:
        return sorted(best)
    return sorted(untimed) if len(untimed) >= MIN_TICKETS else []


def triage_batch(items: list[tuple[str | None, str]], llm: LLM, workers: int = 4,
                 use_rules: bool = True) -> tuple[list[TriageResult], list[int]]:
    def one(it, **kw):
        try:   # one bad ticket must not sink the whole queue
            return triage(it[1], llm, ticket_id=it[0], use_rules=use_rules, **kw)
        except Exception as e:  # noqa: BLE001
            return error_result(it[1], e, it[0])

    with ThreadPoolExecutor(workers) as ex:
        results = list(ex.map(one, items))
    incident = find_incident(results)
    ctx = f"{len(incident)} tickets with server errors arrived within {int(WINDOW.total_seconds() // 60)} minutes."
    for i in incident:
        if results[i].out.category != Category.server_outage or results[i].out.escalation != Escalation.incident:
            results[i] = one(items[i], forced=Category.server_outage, context=ctx)
        results[i].flags.append(f"Part of a suspected incident: {ctx}")
    return results, incident
