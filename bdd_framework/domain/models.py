"""Versioned domain contracts shared by compile, execution, and reporting layers."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import StrEnum
import hashlib
import json
import posixpath
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, PositiveInt, field_validator, model_validator


ASSET_SCHEMA_VERSION = "2.0"


class StrictModel(BaseModel):
    """Base model for externally persisted framework contracts."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True, str_strip_whitespace=True)


class ScenarioScope(StrEnum):
    API = "api"
    API_INDIRECT = "api_indirect"
    E2E_PENDING = "e2e_pending"
    UNRESOLVED = "unresolved"


class BindingStatus(StrEnum):
    CANDIDATE = "candidate"
    CONFIRMED = "confirmed"
    BLOCKED = "blocked"
    NOT_APPLICABLE = "not_applicable"


class ExecutionStatus(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    SKIPPED = "skipped"
    NOT_RUN = "not_run"
    BROKEN = "broken"


class ArtifactNames:
    """Stable filenames for generated quality artifacts."""

    EXECUTION_SUMMARY = "behave_execution_summary.yaml"
    TRACE_MATRIX = "requirement_execution_trace_matrix.csv"
    CANDIDATE_MATRIX = "binding_candidate_debug_matrix.csv"
    COVERAGE_SUMMARY = "coverage_summary.md"
    HUMAN_REPORT = "human_execution_report.md"
    FAILED_CASES = "failed_cases.md"
    UNIFIED_REPORT = "unified_quality_report.md"
    PERFORMANCE_SUMMARY = "performance_summary.yaml"


def normalize_api_path(value: str) -> str:
    """Return a stable OpenAPI path while preserving parameter placeholders."""
    raw = "/" + value.strip().lstrip("/")
    normalized = posixpath.normpath(raw)
    return normalized if normalized.startswith("/") else f"/{normalized}"


class OpenApiOperationIdentity(StrictModel):
    """Globally unambiguous identity for one OpenAPI operation."""

    source_id: str = Field(min_length=1)
    operation_id: str = Field(min_length=1)
    method: str = Field(min_length=1)
    path: str = Field(min_length=1)

    @field_validator("method")
    @classmethod
    def normalize_method(cls, value: str) -> str:
        return value.upper()

    @field_validator("path")
    @classmethod
    def normalize_path(cls, value: str) -> str:
        return normalize_api_path(value)

    @property
    def key(self) -> str:
        return f"{self.source_id}:{self.operation_id}:{self.method}:{self.path}"

    @property
    def fingerprint(self) -> str:
        return hashlib.sha256(self.key.encode("utf-8")).hexdigest()


class AssertionSpec(StrictModel):
    type: str = Field(min_length=1)
    expected: Any = None
    jsonpath: str | None = None


class ExtractSpec(StrictModel):
    jsonpath: str = Field(min_length=1)
    parameter: str | None = None
    param: str | None = None
    first_non_empty: bool = False
    empty_message: str | None = None

    @model_validator(mode="after")
    def require_parameter(self) -> "ExtractSpec":
        if not self.parameter and not self.param:
            raise ValueError("extract 必须提供 parameter 或 param")
        return self


class DatabaseEventuallySpec(StrictModel):
    timeout_seconds: float = Field(default=60, gt=0, le=1800)
    interval_seconds: float = Field(default=2, gt=0, le=300)

    @model_validator(mode="after")
    def validate_interval(self) -> "DatabaseEventuallySpec":
        if self.interval_seconds > self.timeout_seconds:
            raise ValueError("eventually.interval_seconds 不得大于 timeout_seconds")
        return self


class DatabaseResultAssertion(StrictModel):
    type: str = Field(min_length=1)
    operator: str = "=="
    expected: Any
    jsonpath: str | None = None

    @model_validator(mode="after")
    def validate_assertion(self) -> "DatabaseResultAssertion":
        if self.type == "row_count":
            if self.operator not in {"==", "!=", ">", ">=", "<", "<="}:
                raise ValueError("row_count.operator 不受支持")
            if isinstance(self.expected, bool) or not isinstance(self.expected, int):
                raise ValueError("row_count.expected 必须为整数")
            if self.jsonpath:
                raise ValueError("row_count 不支持 jsonpath")
            return self
        if self.type == "jsonpath_equals":
            if not self.jsonpath:
                raise ValueError("jsonpath_equals 必须提供 jsonpath")
            if self.operator != "==":
                raise ValueError("jsonpath_equals 仅支持 ==")
            return self
        raise ValueError(f"不支持的数据库断言类型：{self.type}")


class DatabaseAssertionSpec(StrictModel):
    query_id: str = Field(min_length=1)
    parameters: dict[str, Any] = Field(default_factory=dict)
    assertion: DatabaseResultAssertion
    eventually: DatabaseEventuallySpec | None = None
    extracts: list[ExtractSpec] = Field(default_factory=list)


class DatabaseMutationResultAssertion(StrictModel):
    operator: str = "=="
    expected: int = Field(ge=0)

    @field_validator("operator")
    @classmethod
    def validate_operator(cls, value: str) -> str:
        if value not in {"==", "!=", ">", ">=", "<", "<="}:
            raise ValueError("数据库影响行数比较符不受支持")
        return value


class DatabaseMutationSpec(StrictModel):
    mutation_id: str = Field(min_length=1)
    phase: Literal["before", "after"] = "after"
    parameters: dict[str, Any] = Field(default_factory=dict)
    assertion: DatabaseMutationResultAssertion


class OperationEffect(StrictModel):
    classification: Literal["read_only", "mutating", "unknown"]
    reason: str = ""


class BoundOperation(StrictModel):
    sequence: PositiveInt
    source_id: str = Field(min_length=1)
    operation_id: str = Field(min_length=1)
    method: str = Field(min_length=1)
    path: str = Field(min_length=1)
    case_id: str = Field(min_length=1)
    dataset_id: str | None = None
    assertions: list[AssertionSpec] = Field(default_factory=list)
    extracts: list[ExtractSpec] = Field(default_factory=list)
    database_mutations: list[DatabaseMutationSpec] = Field(default_factory=list)
    database_assertions: list[DatabaseAssertionSpec] = Field(default_factory=list)
    effect: OperationEffect | None = None

    @field_validator("method")
    @classmethod
    def normalize_method(cls, value: str) -> str:
        return value.upper()

    @field_validator("path")
    @classmethod
    def normalize_path(cls, value: str) -> str:
        return normalize_api_path(value)

    @model_validator(mode="after")
    def default_operation_effect(self) -> "BoundOperation":
        if self.effect is None:
            classification = (
                "read_only"
                if self.method in {"GET", "HEAD", "OPTIONS"} and not self.database_mutations
                else "unknown"
            )
            self.effect = OperationEffect(
                classification=classification,
                reason="HTTP method default classification",
            )
        if self.database_mutations and self.effect.classification == "read_only":
            raise ValueError("包含 database_mutations 的 operation 不得标记为 read_only")
        return self

    @property
    def identity(self) -> OpenApiOperationIdentity:
        return OpenApiOperationIdentity(
            source_id=self.source_id,
            operation_id=self.operation_id,
            method=self.method,
            path=self.path,
        )


class RequirementRef(StrictModel):
    requirement_ids: list[str] = Field(default_factory=list, min_length=1)


class ScenarioRef(StrictModel):
    scenario_id: str = ""
    name: str = Field(min_length=1)
    feature_name: str = ""
    source_file: str = Field(min_length=1)
    kind: str = "scenario"
    tags: list[str] = Field(default_factory=list)
    steps: list[str] = Field(default_factory=list)


class OperationCandidate(StrictModel):
    source_id: str = Field(min_length=1)
    operation_id: str = Field(min_length=1)
    method: str = Field(min_length=1)
    path: str = Field(min_length=1)
    openapi_file: str = ""
    confidence: str = "low"
    match_reason: str = ""
    suggested_case_id: str = ""
    suggested_dataset_id: str = ""

    @field_validator("method")
    @classmethod
    def normalize_method(cls, value: str) -> str:
        return value.upper()

    @field_validator("path")
    @classmethod
    def normalize_path(cls, value: str) -> str:
        return normalize_api_path(value)


class BindingReview(StrictModel):
    confirmed_by: str = ""
    confirmed_at: datetime | None = None
    notes: str = ""
    reviewed_fingerprint: str = Field(default="", pattern=r"^[0-9a-f]{64}$|^$")

    @field_validator("confirmed_at", mode="before")
    @classmethod
    def normalize_confirmation_time(cls, value: Any) -> Any:
        if isinstance(value, str) and re_full_date(value):
            return f"{value}T00:00:00Z"
        if isinstance(value, str):
            try:
                datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError as exc:
                raise ValueError("必须是 ISO confirmed_at 日期或时间") from exc
        return value


class ScenarioBinding(StrictModel):
    requirement: RequirementRef = Field(default_factory=RequirementRef)
    scenario: ScenarioRef
    automation_scope: ScenarioScope
    scope_reasons: list[str] = Field(default_factory=list)
    binding_status: BindingStatus
    operation_candidates: list[OperationCandidate] = Field(default_factory=list)
    operations: list[BoundOperation] = Field(default_factory=list)
    examples: list[dict[str, Any]] = Field(default_factory=list)
    review: BindingReview = Field(default_factory=BindingReview)
    unresolved: list[str] = Field(default_factory=list)
    binding_fingerprint: str = ""

    @model_validator(mode="after")
    def validate_review_and_sequence(self) -> "ScenarioBinding":
        if not self.requirement.requirement_ids:
            raise ValueError("Binding 必须包含至少一个 Requirement ID")
        sequences = [item.sequence for item in self.operations]
        if len(sequences) != len(set(sequences)):
            raise ValueError("operations.sequence 必须在 Scenario 内唯一")
        if self.binding_status == BindingStatus.CONFIRMED:
            if not self.scenario.scenario_id:
                raise ValueError("confirmed Binding 必须包含稳定 scenario_id")
            if not self.operations:
                raise ValueError("confirmed Binding 必须包含 operations")
            if not self.review.confirmed_by or not self.review.confirmed_at or not self.review.notes:
                raise ValueError("confirmed Binding 必须填写 confirmed_by、confirmed_at 和 notes")
            if not self.review.reviewed_fingerprint:
                raise ValueError("confirmed Binding 必须包含 reviewed_fingerprint")
            if self.review.reviewed_fingerprint != reviewed_binding_fingerprint(self):
                raise ValueError("confirmed Binding 内容与 reviewed_fingerprint 不一致，必须重新人工评审")
        return self


class BindingDocument(StrictModel):
    version: str = ASSET_SCHEMA_VERSION
    schema_version: str = ASSET_SCHEMA_VERSION
    source_feature: str = Field(min_length=1)
    framework_version: str = ""
    bindings: list[ScenarioBinding]

    @model_validator(mode="after")
    def validate_scenario_ids(self) -> "BindingDocument":
        scenario_ids = [item.scenario.scenario_id for item in self.bindings if item.scenario.scenario_id]
        if len(scenario_ids) != len(set(scenario_ids)):
            raise ValueError("scenario_id 在 Binding 文档内必须唯一")
        return self


class ApiCase(StrictModel):
    """One generated API case after collection-level id extraction."""

    schema_version: str = ASSET_SCHEMA_VERSION
    description: str = ""
    openapi: OpenApiOperationIdentity
    request: dict[str, Any]
    unresolved_fields: list[str] = Field(default_factory=list)
    evidence_required_fields: list[str] = Field(default_factory=list)
    evidence: list["FieldEvidence"] = Field(default_factory=list)


class Dataset(StrictModel):
    """One generated dataset after collection-level id extraction."""

    schema_version: str = ASSET_SCHEMA_VERSION
    case_id: str = Field(min_length=1)
    operation: OpenApiOperationIdentity
    title: str = ""
    purpose: str = ""
    coverage: str = ""
    expected_status_code: int | None = None
    unresolved_fields: list[str] = Field(default_factory=list)
    evidence_required_fields: list[str] = Field(default_factory=list)
    evidence: list["FieldEvidence"] = Field(default_factory=list)
    values: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)


class FieldEvidence(StrictModel):
    field: str = Field(min_length=1)
    source_type: Literal[
        "requirement", "openapi", "user_confirmation", "named_query", "generated_data"
    ]
    source_ref: str = Field(min_length=1)
    note: str = ""


class ExecutionRecord(StrictModel):
    """One concrete case/dataset operation execution."""

    schema_version: str = ASSET_SCHEMA_VERSION
    run_id: str = ""
    execution_id: str = Field(default_factory=lambda: str(uuid4()))
    scenario_id: str = Field(min_length=1)
    scenario_instance_id: str = Field(min_length=1)
    example_index: PositiveInt | None = None
    operation_sequence: PositiveInt
    operation: OpenApiOperationIdentity
    case_id: str = Field(min_length=1)
    dataset_id: str | None = None
    scenario_status: ExecutionStatus
    http_status_code: int | None = None
    failed_step: str = ""
    failure_message: str = ""
    request: dict[str, Any] = Field(default_factory=dict)
    response_body: Any = None
    response_headers: dict[str, str] = Field(default_factory=dict)
    response_media_type: str = ""
    source: str = "http"
    error_stage: str = ""
    error_message: str = ""
    timings_ms: dict[str, float] = Field(default_factory=dict)
    framework_version: str = ""
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @property
    def trace_key(self) -> tuple[str, int, str, str, str | None]:
        return (
            self.scenario_instance_id,
            self.operation_sequence,
            self.operation.key,
            self.case_id,
            self.dataset_id,
        )


class ExecutionSummary(StrictModel):
    """Validated run-isolated evidence emitted by Behave hooks."""

    schema_version: Literal["2.0"] = ASSET_SCHEMA_VERSION
    framework_version: str = ""
    run_id: str = Field(min_length=1)
    project_name: str = Field(min_length=1)
    requirement_name: str = Field(min_length=1)
    environment: dict[str, str]
    executions: list[ExecutionRecord] = Field(default_factory=list)
    database_evidence: list[dict[str, Any]] = Field(default_factory=list)
    database_mutation_evidence: list[dict[str, Any]] = Field(default_factory=list)
    errors: list[dict[str, Any]] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_environment_identity(self) -> "ExecutionSummary":
        _validate_environment_snapshot(self.environment)
        return self


class LatestExecutionPointer(StrictModel):
    version: Literal["1.0"] = "1.0"
    run_id: str = Field(min_length=1)
    execution_summary: str = Field(min_length=1)


class LatestRunManifest(LatestExecutionPointer):
    project_name: str = Field(min_length=1)
    requirement_name: str = Field(min_length=1)
    environment: dict[str, str]
    report_dir: str = Field(min_length=1)
    reports: list[str] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_environment_identity(self) -> "LatestRunManifest":
        _validate_environment_snapshot(self.environment)
        return self


def _validate_environment_snapshot(environment: dict[str, str]) -> None:
    if set(environment) != {"name", "kind", "base_url"}:
        raise ValueError("environment 必须且只能包含 name、kind、base_url")
    if not environment["name"] or not environment["base_url"]:
        raise ValueError("environment.name 和 environment.base_url 不能为空")
    if environment["kind"] not in {"test", "release"}:
        raise ValueError("environment.kind 只允许 test 或 release")


def stable_source_id(source: str) -> str:
    """Create a non-path-leaking, stable source id for an OpenAPI document."""
    normalized = source.replace("\\", "/")
    name = normalized.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    safe = "".join(character.lower() if character.isalnum() else "-" for character in name)
    safe = "-".join(part for part in safe.split("-") if part) or "openapi"
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:8]
    return f"{safe}-{digest}"


def stable_generated_operation_id(source_id: str, method: str, path: str) -> str:
    """Generate an unambiguous operation id when the specification omits one."""
    payload = json.dumps(
        {"source_id": source_id, "method": method.upper(), "path": normalize_api_path(path)},
        sort_keys=True,
        separators=(",", ":"),
    )
    return f"generated_{method.lower()}_{hashlib.sha256(payload.encode('utf-8')).hexdigest()[:12]}"


def reviewed_binding_fingerprint(binding: ScenarioBinding | dict[str, Any]) -> str:
    """Hash exactly the material a human approves for execution."""
    payload = (
        binding.model_dump(mode="json", exclude_none=True)
        if isinstance(binding, ScenarioBinding)
        else binding
    )
    material = {
        key: payload.get(key)
        for key in (
            "requirement",
            "scenario",
            "automation_scope",
            "scope_reasons",
            "operations",
            "examples",
            "unresolved",
        )
    }
    encoded = json.dumps(
        material,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def seal_binding_payload(
    binding: dict[str, Any],
    *,
    reviewer: str,
    confirmed_at: str | datetime,
    notes: str,
) -> dict[str, Any]:
    """Normalize and seal an edited candidate payload for explicit human approval."""
    candidate_payload = dict(binding)
    candidate_payload["binding_status"] = BindingStatus.CANDIDATE.value
    candidate_payload["review"] = {}
    candidate = ScenarioBinding.model_validate(candidate_payload)
    normalized = candidate.model_dump(mode="json", exclude_none=True)
    normalized["binding_status"] = BindingStatus.CONFIRMED.value
    normalized["review"] = {
        "confirmed_by": reviewer,
        "confirmed_at": confirmed_at,
        "notes": notes,
        "reviewed_fingerprint": reviewed_binding_fingerprint(candidate),
    }
    return ScenarioBinding.model_validate(normalized).model_dump(mode="json", exclude_none=True)


def re_full_date(value: str) -> bool:
    parts = value.split("-")
    return len(parts) == 3 and all(part.isdigit() for part in parts) and len(parts[0]) == 4
