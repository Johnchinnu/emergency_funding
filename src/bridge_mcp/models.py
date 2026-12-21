"""Tool output models; their JSON Schemas are published as MCP outputSchema (spec §4, REQ-17)."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Role = Literal["case_worker", "program_manager", "finance"]
Status = Literal["pending", "approved", "rejected", "paid"]


class CallerOut(BaseModel):
    staff_id: str
    display_name: str
    role: Role
    nonprofit_id: str


class Participant(BaseModel):
    id: str
    display_name: str


class ParticipantList(BaseModel):
    participants: list[Participant]


class FundSummary(BaseModel):
    fund_id: str
    name: str
    currency: Literal["USD"] = "USD"
    allocation_cents: int
    committed_cents: int
    paid_cents: int
    available_cents: int
    allocation: str = Field(description="Decimal string, e.g. \"10000.00\"")
    committed: str
    paid: str
    available: str


class FundList(BaseModel):
    funds: list[FundSummary]


class Request(BaseModel):
    id: str
    participant_id: str
    fund_id: str
    purpose: str
    amount_cents: int
    amount: str
    currency: Literal["USD"] = "USD"
    status: Status
    created_by: str
    created_at: str
    decided_by: str | None
    decided_at: str | None
    decision_note: str | None
    paid_by: str | None
    paid_at: str | None
    payment_note: str | None


class AuditEvent(BaseModel):
    action: Literal["created", "approved", "rejected", "paid"]
    actor_id: str
    at: str


class CreateRequestResult(BaseModel):
    request: Request
    replayed: bool = Field(description="True when an earlier request with the same idempotency_key was returned")


class RequestDetail(BaseModel):
    request: Request
    history: list[AuditEvent]


class RequestList(BaseModel):
    requests: list[Request]


class DecisionResult(BaseModel):
    request: Request


class FundEffectResult(BaseModel):
    request: Request
    fund: FundSummary
