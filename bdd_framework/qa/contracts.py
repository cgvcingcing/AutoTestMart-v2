"""Typed Pydantic contracts for Channel-1 executors, execution plans, and unified reports."""

from __future__ import annotations

import json
from hashlib import sha256
from typing import Any, Final, Literal
from uuid import uuid4

from pydantic import Field

from bdd_framework.qa.models import StrictModel, now

MANIFEST_SCHEMA_VERSION: Final = "atm.executor.manifest.v1"
RESULT_SCHEMA_VERSION: Final = "atm.result.v1"
PLAN_SCHEMA_VERSION: Final = "atm.plan.v1"
REPORT_SCHEMA_VERSION: Final = "atm.report.v1"

ExecutionMode = Literal["read", "write"]
Granularity = Literal["single", "suite"]
FindingSeverity = Literal["error", "warning", "info"]
ResultChannel = Literal["executor", "probe", "manual"]
ResultEnvelopeStatus = Literal["passed", "failed", "error", "dry_run", "observed", "skipped"]
ItemStatus = Literal["passed", "failed", "error", "dry_run", "observed", "skipped", "blocked", "untested"]


class CapabilitySpec(StrictModel):
    """Self-described callable capability exposed by a Channel-1 executor."""

    id: str = Field(min_length=1)
    command: list[str] = Field(min_length=1)
    summary: str = Field(min_length=1)
    granularity: Granularity = "single"
    mode: ExecutionMode = "read"
    supports_dry_run: bool = False
    dry_run_flag: str | None = None
    side_effects: list[str] = Field(default_factory=list)
    credential_sources: list[str] = Field(default_factory=list)
    result_flag: list[str] = Field(default_factory=lambda: ["--json"])
    supports_scenario_id: bool = True
    supports_output_file: bool = True
    required_options: list[str] = Field(default_factory=list)
    optional_options: list[str] = Field(default_factory=list)


class ExecutorManifest(StrictModel):
    """Manifest returned by `<executor> manifest --json`."""

    schema_version: Literal["atm.executor.manifest.v1"] = MANIFEST_SCHEMA_VERSION
    executor_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    version: str = Field(min_length=1)
    result_schema_version: Literal["atm.result.v1"] = RESULT_SCHEMA_VERSION
    exit_codes: dict[str, str] = Field(
        default_factory=lambda: {
            "0": "passed / dry_run / observed",
            "1": "business assertion failed",
            "2": "config / auth / transport / timeout error",
        }
    )
    healthcheck_command: list[str] | None = None
    capabilities: list[CapabilitySpec] = Field(min_length=1)

    def capability(self, capability_id: str) -> CapabilitySpec | None:
        return next((item for item in self.capabilities if item.id == capability_id), None)


class ResultFinding(StrictModel):
    """Structured business failure, warning, or observation emitted by an executor."""

    code: str = Field(min_length=1)
    severity: FindingSeverity = "error"
    source: str = ""
    target: str = ""
    expected: str = ""
    actual: str = ""
    message: str = Field(min_length=1)
    hint: str = ""


class StepTrace(StrictModel):
    """Single read/write execution step trace."""

    name: str = Field(min_length=1)
    status: Literal["passed", "failed", "skipped"]
    side_effect: ExecutionMode = "read"
    duration_ms: float = Field(default=0.0, ge=0.0)
    detail: str = ""


class ErrorDetail(StrictModel):
    """Structured non-assertion execution error (exit code 2)."""

    code: str = "EXECUTION_ERROR"
    step: str = ""
    message: str = Field(min_length=1)
    retryable: bool = False
    http_status: int | None = None


class ResultItem(StrictModel):
    """Single normalized verification unit (1 for single-mode, N for suite-mode)."""

    item_id: str = Field(min_length=1)
    scenario_id: str | None = None
    title: str = Field(min_length=1)
    category: str = ""
    status: ItemStatus
    channel: ResultChannel = "executor"
    duration_ms: float = Field(default=0.0, ge=0.0)
    identifiers: dict[str, Any] = Field(default_factory=dict)
    metrics: dict[str, Any] = Field(default_factory=dict)
    findings: list[ResultFinding] = Field(default_factory=list)
    details: dict[str, Any] = Field(default_factory=dict)
    note: str = ""


class ResultSummary(StrictModel):
    """Compact summary counters for one executor run."""

    total: int = Field(default=0, ge=0)
    passed: int = Field(default=0, ge=0)
    failed: int = Field(default=0, ge=0)
    error: int = Field(default=0, ge=0)
    skipped: int = Field(default=0, ge=0)
    observed: int = Field(default=0, ge=0)
    headline: str = ""


class ExecutionResult(StrictModel):
    """Top-level result envelope (`atm.result.v1`) produced by all Channel-1 executors."""

    schema_version: Literal["atm.result.v1"] = RESULT_SCHEMA_VERSION
    executor_id: str = Field(min_length=1)
    capability: str = Field(min_length=1)
    run_id: str = Field(default_factory=lambda: f"run-{uuid4().hex[:12]}")
    scenario_id: str | None = None
    status: ResultEnvelopeStatus
    mode: ExecutionMode = "read"
    dry_run: bool = False
    started_at: str = Field(default_factory=now)
    finished_at: str = Field(default_factory=now)
    duration_ms: float = Field(default=0.0, ge=0.0)
    target_origins: dict[str, str] = Field(default_factory=dict)
    summary: ResultSummary = Field(default_factory=ResultSummary)
    items: list[ResultItem] = Field(default_factory=list)
    steps: list[StepTrace] = Field(default_factory=list)
    error: ErrorDetail | None = None
    artifacts: dict[str, str] = Field(default_factory=dict)
    meta: dict[str, Any] = Field(default_factory=dict)


class PlanEntry(StrictModel):
    """One scheduled invocation inside a one-page execution plan."""

    entry_id: str = Field(min_length=1)
    executor: str = Field(min_length=1)
    executor_id: str = Field(min_length=1)
    executor_version: str = ""
    capability: str = Field(min_length=1)
    command: list[str] = Field(min_length=1)
    args: list[str] = Field(default_factory=list)
    scenario_id: str | None = None
    scenario_map: dict[str, str] = Field(default_factory=dict)
    title: str = ""
    mode: ExecutionMode
    effective_mode: ExecutionMode
    dry_run: bool = False
    dry_run_flag: str | None = None
    result_flag: list[str] = Field(default_factory=lambda: ["--json"])
    supports_scenario_id: bool = True
    supports_output_file: bool = True
    side_effects: list[str] = Field(default_factory=list)
    credential_sources: list[str] = Field(default_factory=list)


class PlanApproval(StrictModel):
    """Fingerprint-bound human confirmation for mutating execution plans."""

    approved: bool = True
    plan_fingerprint: str = Field(min_length=1)
    approved_at: str = Field(default_factory=now)
    note: str = ""


class ExecutionPlan(StrictModel):
    """One-page execution plan (`atm.plan.v1`) supporting tiered read/write gating."""

    schema_version: Literal["atm.plan.v1"] = PLAN_SCHEMA_VERSION
    plan_id: str = Field(default_factory=lambda: f"plan-{uuid4().hex[:12]}")
    title: str = Field(min_length=1, max_length=200)
    created_at: str = Field(default_factory=now)
    requirement_id: str | None = None
    source_fingerprint: str = ""
    requires_write_approval: bool = False
    entries: list[PlanEntry] = Field(default_factory=list)
    manual_scenarios: list[str] = Field(default_factory=list)
    plan_fingerprint: str = ""
    approval: PlanApproval | None = None


class ReportCounts(StrictModel):
    """Strict separation of executed vs unexecuted verification counts."""

    total: int = 0
    executed: int = 0
    not_executed: int = 0
    passed: int = 0
    failed: int = 0
    error: int = 0
    observed: int = 0
    dry_run: int = 0
    blocked: int = 0
    skipped: int = 0
    untested: int = 0


class FindingGroup(StrictModel):
    """Deduplicated cluster of findings grouped by severity and error code."""

    code: str
    severity: FindingSeverity
    source: str = ""
    count: int = 0
    items: list[str] = Field(default_factory=list)
    sample_message: str = ""
    sample_expected: str = ""
    sample_actual: str = ""
    hint: str = ""


class ReportEntry(StrictModel):
    """Unified row displayed in HTML/MD reports across automated and manual channels."""

    entry_id: str
    scenario_id: str | None = None
    title: str
    category: str = ""
    channel: ResultChannel
    executor_id: str = ""
    capability: str = ""
    mode: ExecutionMode = "read"
    status: ItemStatus
    duration_ms: float = 0.0
    identifiers: dict[str, Any] = Field(default_factory=dict)
    metrics: dict[str, Any] = Field(default_factory=dict)
    findings: list[ResultFinding] = Field(default_factory=list)
    steps: list[StepTrace] = Field(default_factory=list)
    error: ErrorDetail | None = None
    details: dict[str, Any] = Field(default_factory=dict)
    artifacts: dict[str, str] = Field(default_factory=dict)
    note: str = ""


class UnifiedReport(StrictModel):
    """Multi-channel aggregated test report (`atm.report.v1`)."""

    schema_version: Literal["atm.report.v1"] = REPORT_SCHEMA_VERSION
    report_id: str = Field(default_factory=lambda: f"rpt-{uuid4().hex[:12]}")
    title: str = Field(min_length=1, max_length=200)
    generated_at: str = Field(default_factory=now)
    requirement_id: str | None = None
    source_fingerprint: str = ""
    plan_id: str | None = None
    total_duration_ms: float = 0.0
    counts: ReportCounts = Field(default_factory=ReportCounts)
    channels: dict[str, int] = Field(default_factory=dict)
    executors: list[dict[str, Any]] = Field(default_factory=list)
    target_origins: dict[str, str] = Field(default_factory=dict)
    seeds: list[str] = Field(default_factory=list)
    redaction_clean: bool = True
    redaction_warnings: list[str] = Field(default_factory=list)
    finding_groups: list[FindingGroup] = Field(default_factory=list)
    entries: list[ReportEntry] = Field(default_factory=list)
    unexecuted_notes: list[dict[str, str]] = Field(default_factory=list)
    artifacts: dict[str, str] = Field(default_factory=dict)


def compute_plan_fingerprint(plan: ExecutionPlan) -> str:
    """Compute a deterministic fingerprint binding upstream sources, commands, and side effects."""
    payload = {
        "requirement_id": plan.requirement_id,
        "source_fingerprint": plan.source_fingerprint,
        "manual_scenarios": sorted(plan.manual_scenarios),
        "entries": [
            {
                "entry_id": entry.entry_id,
                "executor": entry.executor,
                "executor_id": entry.executor_id,
                "executor_version": entry.executor_version,
                "capability": entry.capability,
                "command": entry.command,
                "args": entry.args,
                "scenario_id": entry.scenario_id,
                "scenario_map": entry.scenario_map,
                "mode": entry.mode,
                "effective_mode": entry.effective_mode,
                "dry_run": entry.dry_run,
                "side_effects": entry.side_effects,
            }
            for entry in plan.entries
        ],
    }
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return sha256(encoded).hexdigest()
