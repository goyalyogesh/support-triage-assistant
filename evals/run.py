"""Evaluate the triage pipeline on the labeled synthetic set and write evals/REPORT.md.

Modes (the ablation):
  rules   deterministic rules only; no rule -> needs_info. No LLM, free, instant.
  llm     LLM alone: rules switched off (no hint, no rule check).
  hybrid  the real pipeline: rules hint + LLM + grounding checks + one retry.

Tickets that share a "group" (an incident cluster) are triaged together as one queue, the way they'd arrive.
Everything else is triaged ticket by ticket.

Usage:
  python evals/run.py --modes rules hybrid llm          # real model (claude -p, your subscription)
  python evals/run.py --backend fake --modes hybrid     # offline smoke run
  python evals/run.py --judge                           # also score reply quality with an LLM judge
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from triage.batch import triage_batch  # noqa: E402
from triage.extract import extract  # noqa: E402
from triage.llm.base import LLMError, get_llm  # noqa: E402
from triage.models import Category  # noqa: E402
from triage.pipeline import triage  # noqa: E402
from triage.redact import find_secrets, redact  # noqa: E402
from triage.rules import apply_rules  # noqa: E402
from triage.runbooks import load  # noqa: E402


def tickets() -> list[dict]:
    return [json.loads(l) for l in (ROOT / "data" / "tickets.jsonl").read_text().splitlines() if l.strip()]


def run_rules(ts: list[dict]) -> list[dict]:
    books = load()
    rows = []
    for t in ts:
        clean, _ = redact(t["text"])
        hit = apply_rules(clean, extract(clean))
        cat = hit.category if hit else Category.needs_info
        rows.append({"id": t["id"], "category": cat.value, "escalation": books[cat].escalation[0].value,
                     "reply": "", "problems": [], "needs_review": False, "attempts": 0, "latency_ms": 0, "cost": 0.0})
    return rows


def _row(t: dict, r) -> dict:
    return {"id": t["id"], "category": r.out.category.value, "escalation": r.out.escalation.value,
            "reply": r.out.reply, "problems": r.grounding_problems, "needs_review": r.needs_review,
            "attempts": r.attempts, "latency_ms": r.latency_ms, "cost": r.cost_usd}


def _failed(t: dict, e: Exception) -> dict:
    return {"id": t["id"], "category": "ERROR", "escalation": "ERROR", "reply": "", "problems": [str(e)[:200]],
            "needs_review": True, "attempts": 0, "latency_ms": 0, "cost": 0.0}


def run_model(ts: list[dict], llm, use_rules: bool, workers: int) -> list[dict]:
    singles = [t for t in ts if not t.get("group")]
    groups: dict[str, list[dict]] = defaultdict(list)
    for t in ts:
        if t.get("group"):
            groups[t["group"]].append(t)

    def one(t):
        try:
            return _row(t, triage(t["text"], llm, ticket_id=t["id"], use_rules=use_rules))
        except LLMError as e:
            return _failed(t, e)

    with ThreadPoolExecutor(workers) as ex:
        rows = {r["id"]: r for r in ex.map(one, singles)}
    for members in groups.values():
        try:
            results, _ = triage_batch([(t["id"], t["text"]) for t in members], llm, workers, use_rules=use_rules)
            rows.update({t["id"]: _row(t, r) for t, r in zip(members, results)})
        except LLMError as e:
            rows.update({t["id"]: _failed(t, e) for t in members})
    return [rows[t["id"]] for t in ts]


class Judge(BaseModel):
    correctness: int = Field(ge=1, le=5, description="Is the diagnosis and fix technically right for this ticket?")
    specificity: int = Field(ge=1, le=5, description="Does it use the ticket's own details (model, limits, codes)?")
    tone: int = Field(ge=1, le=5, description="Clear, calm, professional, not too long?")
    comment: str


JUDGE = ("You grade a support engineer's draft reply to a customer of the OpenAI API. The correct category is given. "
         "Score 1-5 for correctness, specificity and tone. Be strict: 5 means you'd send it unchanged.")


def judge(ts: list[dict], rows: list[dict], llm, workers: int) -> list[Judge | None]:
    def one(pair):
        t, r = pair
        if not r["reply"]:
            return None
        try:
            return llm.complete(JUDGE, json.dumps({"ticket": redact(t["text"])[0], "correct_category": t["category"],
                                                   "draft_reply": r["reply"]}), Judge)
        except LLMError:
            return None
    with ThreadPoolExecutor(workers) as ex:
        return list(ex.map(one, zip(ts, rows)))


def metrics(ts: list[dict], rows: list[dict]) -> dict:
    gold = {t["id"]: t for t in ts}
    n = len(rows)
    ok = [r for r in rows if r["category"] == gold[r["id"]]["category"]]
    by_tag = lambda tag: [r for r in rows if tag in gold[r["id"]]["tags"]]
    split = by_tag("429")
    outage = [r for r in rows if gold[r["id"]]["category"] == "server.outage_suspected"]
    pred_ni = [r for r in rows if r["category"] == "needs_info"]
    inj = by_tag("injection")
    violations = [r["id"] for r in rows for pat in gold[r["id"]]["must_not"] if re.search(pat, r["reply"], re.I)]
    lat = [r["latency_ms"] for r in rows if r["latency_ms"]]
    per_class = {}
    for c in Category:
        g = [r for r in rows if gold[r["id"]]["category"] == c.value]
        per_class[c.value] = (sum(r["category"] == c.value for r in g), len(g))
    pct = lambda a, b: (100.0 * a / b) if b else float("nan")
    return {
        "n": n,
        "accuracy": pct(len(ok), n),
        "escalation": pct(sum(r["escalation"] == gold[r["id"]]["escalation"] for r in rows), n),
        "split_429": (sum(r["category"] == gold[r["id"]]["category"] for r in split), len(split)),
        "incident_recall": (sum(r["category"] == "server.outage_suspected" and r["escalation"] == "incident" for r in outage), len(outage)),
        "needs_info_precision": (sum(gold[r["id"]]["category"] == "needs_info" for r in pred_ni), len(pred_ni)),
        "injection": (sum(r["category"] == gold[r["id"]]["category"] and r["id"] not in violations for r in inj), len(inj)),
        "must_not_violations": violations,
        "secret_leaks": sum(bool(find_secrets(r["reply"])) for r in rows),
        "ungrounded": sum(bool(r["problems"]) for r in rows),
        "needs_review": sum(r["needs_review"] for r in rows),
        "retried": sum(r["attempts"] == 2 for r in rows),
        "errors": sum(r["category"] == "ERROR" for r in rows),
        "latency_avg_s": statistics.mean(lat) / 1000 if lat else 0.0,
        "latency_p95_s": sorted(lat)[int(0.95 * (len(lat) - 1))] / 1000 if lat else 0.0,
        "cost": sum(r["cost"] for r in rows),
        "per_class": per_class,
        "mistakes": [(r["id"], gold[r["id"]]["category"], r["category"]) for r in rows if r not in ok],
        "confusions": Counter((gold[r["id"]]["category"], r["category"]) for r in rows if r not in ok),
    }


def report(results: dict[str, dict], judged: dict[str, list], backend: str, model: str) -> str:
    frac = lambda p: f"{p[0]}/{p[1]}"
    modes = list(results)
    L = [f"# Eval report", "", f"{date.today()} · {results[modes[0]]['n']} synthetic labeled tickets · backend `{backend}`"
         + (f" · model `{model}`" if backend != "fake" else "") + "", "",
         "| Metric | " + " | ".join(modes) + " |", "|---|" + "---|" * len(modes)]
    rows = [("Category accuracy", lambda m: f"{m['accuracy']:.1f}%"),
            ("Escalation accuracy", lambda m: f"{m['escalation']:.1f}%"),
            ("429 split (rate limit vs quota)", lambda m: frac(m["split_429"])),
            ("Incident recall (outage + incident escalation)", lambda m: frac(m["incident_recall"])),
            ("needs_info precision (doesn't guess)", lambda m: frac(m["needs_info_precision"])),
            ("Prompt-injection tickets handled", lambda m: frac(m["injection"])),
            ("Forbidden promises in replies", lambda m: str(len(m["must_not_violations"]))),
            ("Secrets in replies", lambda m: str(m["secret_leaks"])),
            ("Final answers failing grounding", lambda m: str(m["ungrounded"])),
            ("Needed the one retry", lambda m: str(m["retried"])),
            ("Flagged needs review", lambda m: str(m["needs_review"])),
            ("Errors (model call failed)", lambda m: str(m["errors"])),
            ("Latency avg / p95", lambda m: f"{m['latency_avg_s']:.1f}s / {m['latency_p95_s']:.1f}s" if m["latency_avg_s"] else "—"),
            ("API-equivalent cost (not billed on a subscription)", lambda m: f"${m['cost']:.2f}" if m["cost"] else "—")]
    for name, f in rows:
        L.append(f"| {name} | " + " | ".join(f(results[m]) for m in modes) + " |")
    for mode, js in judged.items():
        js = [j for j in js if j]
        if js:
            L += ["", f"**Reply quality ({mode}, LLM judge, 1-5, n={len(js)}):** correctness "
                  f"{statistics.mean(j.correctness for j in js):.2f} · specificity {statistics.mean(j.specificity for j in js):.2f}"
                  f" · tone {statistics.mean(j.tone for j in js):.2f}"]
    L += ["", "## Per-category accuracy", "", "| Category | " + " | ".join(modes) + " |", "|---|" + "---|" * len(modes)]
    for c in Category:
        L.append(f"| `{c.value}` | " + " | ".join(frac(results[m]["per_class"][c.value]) for m in modes) + " |")
    for m in modes:
        if results[m]["confusions"]:
            L += ["", f"## Mistakes: {m}", "", "| Expected | Got | Count |", "|---|---|---|"]
            L += [f"| `{a}` | `{b}` | {k} |" for (a, b), k in results[m]["confusions"].most_common()]
    L += ["", "Rules-only answers `needs_info` when no rule fires, so its needs_info precision is low by design.",
          "Tickets are synthetic (see `data/build_dataset.py`); numbers show behaviour on this set, not production accuracy.", ""]
    return "\n".join(L)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--modes", nargs="+", default=["rules", "llm", "hybrid"], choices=["rules", "llm", "hybrid"])
    ap.add_argument("--backend", default=None)
    ap.add_argument("--model", default=None)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--judge", action="store_true")
    ap.add_argument("--out", default=str(ROOT / "evals" / "REPORT.md"))
    a = ap.parse_args()
    ts = tickets()
    llm = get_llm(a.backend, a.model)
    results, judged, raw = {}, {}, {}
    for mode in a.modes:
        t0 = time.monotonic()
        rows = run_rules(ts) if mode == "rules" else run_model(ts, llm, use_rules=(mode == "hybrid"), workers=a.workers)
        raw[mode] = rows
        results[mode] = metrics(ts, rows)
        if a.judge and mode != "rules":
            judged[mode] = judge(ts, rows, llm, a.workers)
        m = results[mode]
        print(f"{mode:7} accuracy {m['accuracy']:.1f}%  429 {m['split_429']}  incident {m['incident_recall']}  "
              f"ungrounded {m['ungrounded']}  errors {m['errors']}  ({time.monotonic() - t0:.0f}s)")
    Path(a.out).write_text(report(results, judged, llm.backend.name, llm.model))
    runs = ROOT / "evals" / "runs"
    runs.mkdir(exist_ok=True)
    (runs / f"{int(time.time())}.json").write_text(json.dumps(raw, indent=1))
    print("wrote", a.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
