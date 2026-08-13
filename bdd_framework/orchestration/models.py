"""Versioned orchestration state shared by the AI orchestration layer and AutoTestMart CLI."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import StrEnum
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field


ORCHESTRATION_VERSION = "1.0"


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True, str_strip_whitespace=True)


class GateStatus(StrEnum):
    PENDING = "pending"
    PASSED = "passed"
    APPROVED = "approved"
    BLOCKED = "blocked"
    NOT_APPLICABLE = "not_applicable"


GateId = Literal["G0", "G1", "G2", "G3", "G4", "G5", "G6", "G7", "G8", "G9"]


class GateRecord(StrictModel):
    gate_id: GateId
    title: str
    status: GateStatus = GateStatus.PENDING
    summary: str = ""
    evidence_hash: str = ""
    evidence: list[str] = Field(default_factory=list)
    reviewer: str = ""
    reviewed_at: datetime | None = None


class HistoryEvent(StrictModel):
    occurred_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    event: str
    detail: str
    evidence: list[str] = Field(default_factory=list)


class ExecutionApproval(StrictModel):
    reviewer: str = Field(min_length=1)
    note: str = Field(min_length=1)
    tags: str | None = None
    allure: bool = False
    fingerprint: str = Field(min_length=1)
    approved_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    consumed_at: datetime | None = None


class OrchestrationState(StrictModel):
    version: Literal["1.0"] = ORCHESTRATION_VERSION
    session_id: str = Field(default_factory=lambda: str(uuid4()))
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    input_hashes: dict[str, str] = Field(default_factory=dict)
    prepared_input_hashes: dict[str, str] = Field(default_factory=dict)
    reviewer: str = ""
    execution_approval: ExecutionApproval | None = None
    gates: dict[str, GateRecord]
    failure_iterations: int = 0
    max_failure_iterations: int = 2
    retry_analysis_required: bool = False
    last_exit_code: int | None = None
    last_run_id: str = ""
    last_refresh_duration_ms: float = Field(default=0.0, ge=0)
    history: list[HistoryEvent] = Field(default_factory=list)
