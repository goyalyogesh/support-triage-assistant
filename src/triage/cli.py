"""CLI: triage a ticket from a file or stdin, triage a JSONL queue, or start the local web UI."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .llm.base import get_llm
from .models import TriageResult


def render(r: TriageResult) -> str:
    o = r.out
    lines = [f"Category:   {o.category.value}  (confidence {o.confidence:.2f})",
             f"Escalation: {o.escalation.value}  — {o.escalation_reason}",
             f"Rule:       {r.rule.rule + ' → ' + r.rule.category.value if r.rule else '—'}",
             f"Root cause: {o.root_cause}", "", "Evidence:"]
    lines += [f"  “{e}”" for e in o.evidence]
    lines += ["", "Fix steps:"] + [f"  {i}. [{s.step_id}] {s.text}" for i, s in enumerate(o.fix_steps, 1)]
    if o.questions_for_customer:
        lines += ["", "Ask the customer:"] + [f"  - {q}" for q in o.questions_for_customer]
    lines += ["", "─── Draft reply (review before sending) ───", o.reply, "───"]
    if r.flags or r.grounding_problems:
        lines += ["", "⚠ " + ("NEEDS REVIEW" if r.needs_review else "Notes")]
        lines += [f"  - {x}" for x in r.flags + r.grounding_problems]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="triage", description="Triage OpenAI API support tickets")
    ap.add_argument("--backend", help="claude_cli (default) or fake")
    ap.add_argument("--model", help="claude model alias: haiku, sonnet (default), opus")
    sub = ap.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("ticket", help="triage one ticket (file path, or '-' / nothing for stdin)")
    t.add_argument("path", nargs="?", default="-")
    t.add_argument("--json", action="store_true", help="print the full JSON result")
    b = sub.add_parser("batch", help="triage a JSONL file of {id, text} and detect incidents")
    b.add_argument("path")
    s = sub.add_parser("serve", help="start the web UI on http://127.0.0.1:8770")
    s.add_argument("--port", type=int, default=8770)
    a = ap.parse_args(argv)

    if a.cmd == "serve":
        import os
        import uvicorn
        if a.backend:
            os.environ["TRIAGE_LLM"] = a.backend
        if a.model:
            os.environ["TRIAGE_MODEL"] = a.model
        uvicorn.run("triage.api:app", host="127.0.0.1", port=a.port)
        return 0
    llm = get_llm(a.backend, a.model)
    if a.cmd == "ticket":
        from .pipeline import triage
        text = sys.stdin.read() if a.path == "-" else Path(a.path).read_text()
        r = triage(text, llm)
        print(r.model_dump_json(indent=2) if a.json else render(r))
        return 0
    from .batch import triage_batch
    rows = [json.loads(l) for l in Path(a.path).read_text().splitlines() if l.strip()]
    results, incident = triage_batch([(r.get("id"), r["text"]) for r in rows], llm)
    for r in results:
        print(f"{r.ticket_id or '-':<10} {r.out.category.value:<32} {r.out.escalation.value:<12} "
              f"{'REVIEW' if r.needs_review else ''}")
    if incident:
        print(f"\nSuspected incident: {len(incident)} tickets ({', '.join(str(results[i].ticket_id) for i in incident)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
