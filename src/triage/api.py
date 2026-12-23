"""Local web API + static UI. Binds to 127.0.0.1; refuses foreign Host headers, cross-site and non-JSON POSTs."""
from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from . import ROOT
from .batch import triage_batch
from .llm.base import LLMError, get_llm
from .pipeline import triage
from .redact import RedactionError

app = FastAPI(title="Support Triage Assistant", docs_url="/api/docs")
ALLOWED_HOSTS = {"127.0.0.1", "localhost"}


@app.middleware("http")
async def local_only(request: Request, call_next):
    host = request.headers.get("host", "")
    if host.rsplit(":", 1)[0] not in ALLOWED_HOSTS:
        return JSONResponse({"detail": "unexpected Host header"}, status_code=403)
    if request.method == "POST":
        origin = request.headers.get("origin")
        if origin and origin not in (f"http://{host}", f"https://{host}"):
            return JSONResponse({"detail": "cross-origin request refused"}, status_code=403)
        if "application/json" not in request.headers.get("content-type", ""):
            return JSONResponse({"detail": "JSON required"}, status_code=415)
    return await call_next(request)


class TicketIn(BaseModel):
    text: str = Field(min_length=1, max_length=20_000)


class BatchIn(BaseModel):
    tickets: list[TicketIn] = Field(min_length=1, max_length=50)


@app.post("/api/triage")
def triage_one(body: TicketIn):
    try:
        return triage(body.text, get_llm()).model_dump(mode="json")
    except RedactionError:
        return JSONResponse({"detail": "a secret could not be removed safely; nothing was sent to the model"}, status_code=422)
    except LLMError as e:
        return JSONResponse({"detail": str(e)}, status_code=502)


@app.post("/api/batch")
def triage_many(body: BatchIn):
    try:
        results, incident = triage_batch([(str(i + 1), t.text) for i, t in enumerate(body.tickets)], get_llm())
    except LLMError as e:
        return JSONResponse({"detail": str(e)}, status_code=502)
    return {"results": [r.model_dump(mode="json") for r in results], "incident": [i + 1 for i in incident]}


@app.get("/api/samples")
def samples():
    import json
    path = ROOT / "data" / "samples.json"
    return json.loads(path.read_text()) if path.exists() else []


@app.get("/")
def index():
    return FileResponse(ROOT / "web" / "index.html")
