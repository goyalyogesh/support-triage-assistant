"""Data types shared by the pipeline. The LLM output schema (TriageOut) is the contract with the model."""
from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field


class Category(str, Enum):
    auth_invalid_key = "auth.invalid_key"
    auth_wrong_org_or_project = "auth.wrong_org_or_project"
    permission_model_access = "permission.model_access"
    rate_limit = "rate_limit.requests_or_tokens"
    quota_insufficient = "quota.insufficient"
    context_length = "bad_request.context_length"
    invalid_params = "bad_request.invalid_params"
    not_found = "not_found.model_or_resource"
    server_transient = "server.transient"
    server_outage = "server.outage_suspected"
    client_environment = "client.environment"
    needs_info = "needs_info"


class Escalation(str, Enum):
    none = "none"
    engineering = "engineering"
    incident = "incident"
    billing = "billing"
    needs_info = "needs_info"


class Signals(BaseModel):
    """Facts pulled out of the ticket by regex. Deterministic, so they can be trusted and shown to the human."""
    status: int | None = None
    error_type: str | None = None
    error_code: str | None = None
    exception: str | None = None
    request_ids: list[str] = []
    models: list[str] = []
    sdk: str | None = None
    language: str | None = None
    timestamps: list[str] = []
    rate_limit_kind: str | None = None   # RPM / TPM / RPD / ...
    keywords: list[str] = []


class RuleHit(BaseModel):
    rule: str
    category: Category
    evidence: str


class FixStep(BaseModel):
    step_id: str = Field(description="Runbook step id this step is based on, e.g. 'quota.insufficient#1'")
    text: str = Field(description="The step, tailored to this customer's situation")


class TriageOut(BaseModel):
    """What the LLM must return (enforced as a JSON schema)."""
    category: Category
    confidence: float = Field(ge=0, le=1)
    evidence: list[str] = Field(description="Short exact quotes from the ticket that support the category")
    root_cause: str = Field(description="One or two sentences: the most likely cause")
    fix_steps: list[FixStep] = Field(description="Steps from the chosen category's runbook, tailored")
    escalation: Escalation
    escalation_reason: str
    questions_for_customer: list[str] = Field(description="Missing information to ask for; empty if none")
    reply: str = Field(description="The draft reply to the customer, plain text, ready for a human to edit")


class TriageResult(BaseModel):
    """Everything the UI/CLI shows. `needs_review` means a human must look closely before sending."""
    ticket_id: str | None = None
    redacted_text: str
    redactions: dict[str, int]
    signals: Signals
    rule: RuleHit | None
    out: TriageOut
    grounding_problems: list[str] = []
    step_sources: dict[str, str] = {}   # runbook step id -> original runbook text, shown next to the tailored step
    attempts: int = 1
    needs_review: bool = False
    flags: list[str] = []
    backend: str = ""
    cost_usd: float = 0.0   # claude -p reports an API-equivalent cost; on a subscription nothing is billed
    latency_ms: int = 0
