"""Build the authoritative Requirement-to-Execution trace from scenario bindings."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from bdd_framework.bdd.examples import expand_for_examples
from bdd_framework.binding.repository import load_binding_documents
from bdd_framework.domain import OpenApiOperationIdentity
from bdd_framework.infrastructure.yaml import load_yaml


def build_binding_trace_rows(binding_dir: Path, execution_summary_path: Path) -> list[dict[str, Any]]:
    """Build primary trace rows from reviewed bindings rather than heuristic matching."""
    executions = _load_executions(execution_summary_path)
    rows: list[dict[str, Any]] = []
    for binding_path, model in load_binding_documents(binding_dir):
        document = model.model_dump(mode="python", exclude_none=True)
        for binding in document.get("bindings", []):
            operations = binding.get("operations", []) or []
            if not operations:
                rows.append(_base_row(binding_path, binding, document))
                continue
            examples = binding.get("examples", []) or []
            for index, operation in enumerate(operations, start=1):
                for expanded_operation, example_index in expand_for_examples(operation, examples):
                    row = _base_row(binding_path, binding, document)
                    row.update(_operation_fields(binding, expanded_operation, index))
                    if example_index is not None:
                        row["example_index"] = example_index + 1
                        row["scenario_instance_id"] = (
                            f"{row['scenario_id']}#example-{example_index + 1:03d}"
                        )
                    matched = _match_executions(
                        executions,
                        row,
                    )
                    _merge_execution(row, matched)
                    rows.append(row)
    return rows


def build_candidate_debug_rows(binding_dir: Path) -> list[dict[str, Any]]:
    """Flatten all machine-generated candidates for review/debugging only."""
    rows: list[dict[str, Any]] = []
    for binding_path, model in load_binding_documents(binding_dir):
        document = model.model_dump(mode="python", exclude_none=True)
        for binding in document.get("bindings", []):
            candidates = binding.get("operation_candidates", []) or []
            if not candidates:
                rows.append(_base_row(binding_path, binding, document))
                continue
            for index, candidate in enumerate(candidates, start=1):
                row = _base_row(binding_path, binding, document)
                row.update(
                    {
                        "operation_sequence": index,
                        "source_id": candidate.get("source_id", ""),
                        "operation_id": candidate.get("operation_id", ""),
                        "method": candidate.get("method", ""),
                        "path": candidate.get("path", ""),
                        "openapi_file": candidate.get("openapi_file", ""),
                        "match_confidence": candidate.get("confidence", ""),
                        "match_reason": candidate.get("match_reason", ""),
                        "case_id": candidate.get("suggested_case_id", ""),
                        "dataset_id": candidate.get("suggested_dataset_id", ""),
                    }
                )
                rows.append(row)
    return rows


def _base_row(binding_path: Path, binding: dict[str, Any], document: dict[str, Any]) -> dict[str, Any]:
    scenario = binding.get("scenario", {}) or {}
    scope = binding.get("automation_scope", "unresolved")
    status = binding.get("binding_status", "blocked")
    execution_status = "e2e_pending" if scope == "e2e_pending" else "not_run"
    assertion_result = "不适用（待 E2E）" if scope == "e2e_pending" else "未执行"
    return {
        "requirement_id": ",".join((binding.get("requirement", {}) or {}).get("requirement_ids", [])),
        "scenario_id": scenario.get("scenario_id", ""),
        "scenario_instance_id": scenario.get("scenario_id", ""),
        "example_index": "",
        "design_feature_file": scenario.get("source_file") or document.get("source_feature", ""),
        "feature_file": scenario.get("source_file") or document.get("source_feature", ""),
        "scenario_name": scenario.get("name", ""),
        "scenario_tags": " ".join(scenario.get("tags", []) or []),
        "automation_scope": scope,
        "scope_reasons": "；".join(binding.get("scope_reasons", []) or []),
        "binding_status": status,
        "binding_file": str(binding_path),
        "operation_sequence": "",
        "source_id": "",
        "operation_id": "",
        "method": "",
        "path": "",
        "openapi_file": "",
        "match_confidence": "",
        "match_reason": "",
        "case_id": "",
        "dataset_id": "",
        "execution_status": execution_status,
        "scenario_final_status": execution_status,
        "expected_result": "",
        "actual_result": "待 E2E 接入" if scope == "e2e_pending" else "未执行",
        "assertion_result": assertion_result,
        "failure_root_cause": "",
        "failed_step": "",
        "input_data": "",
        "quality_coverage": f"scope={scope}; binding={status}",
        "http_status_code": "",
        "execution_id": "",
        "run_id": "",
        "framework_version": document.get("framework_version", ""),
        "schema_version": document.get("schema_version", document.get("version", "")),
        "id": scenario.get("scenario_id", ""),
        "title": scenario.get("name", ""),
        "unresolved": "；".join(binding.get("unresolved", []) or []),
    }


def _operation_fields(binding: dict[str, Any], operation: dict[str, Any], index: int) -> dict[str, Any]:
    candidate = _candidate_for_operation(binding, operation)
    return {
        "operation_sequence": operation.get("sequence", index),
        "source_id": operation.get("source_id") or candidate.get("source_id", ""),
        "operation_id": operation.get("operation_id") or candidate.get("operation_id", ""),
        "method": operation.get("method") or candidate.get("method", ""),
        "path": operation.get("path") or candidate.get("path", ""),
        "openapi_file": operation.get("openapi_file") or candidate.get("openapi_file", ""),
        "match_confidence": candidate.get("confidence", "confirmed"),
        "match_reason": candidate.get("match_reason", "人工确认 Binding"),
        "case_id": operation.get("case_id", ""),
        "dataset_id": operation.get("dataset_id", ""),
        "expected_result": _expected_assertions(operation.get("assertions", []) or []),
    }


def _candidate_for_operation(binding: dict[str, Any], operation: dict[str, Any]) -> dict[str, Any]:
    identity_fields = ("source_id", "operation_id", "method", "path")
    try:
        expected = OpenApiOperationIdentity.model_validate(
            {key: operation.get(key) for key in identity_fields}
        )
    except Exception:
        return {}
    for candidate in binding.get("operation_candidates", []) or []:
        try:
            candidate_identity = OpenApiOperationIdentity.model_validate(
                {key: candidate.get(key) for key in identity_fields}
            )
        except Exception:
            continue
        if candidate_identity == expected:
            return candidate
    return {}


def _load_executions(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    data = load_yaml(path)
    executions = data.get("executions", []) if isinstance(data, dict) else []
    return executions if isinstance(executions, list) else []


def _match_executions(executions: list[dict[str, Any]], row: dict[str, Any]) -> list[dict[str, Any]]:
    def matches(item: dict[str, Any]) -> bool:
        identity = item.get("operation", {}) or {}
        row_instance = str(row.get("scenario_instance_id") or row.get("scenario_id") or "")
        item_instance = str(item.get("scenario_instance_id") or item.get("scenario_id") or "")
        return (
            bool(row.get("scenario_id"))
            and str(item.get("scenario_id", "")) == str(row["scenario_id"])
            and item_instance == row_instance
            and int(item.get("operation_sequence", 0) or 0) == int(row.get("operation_sequence", 0) or 0)
            and item.get("case_id") == row.get("case_id")
            and (not row.get("dataset_id") or item.get("dataset_id") == row.get("dataset_id"))
            and identity.get("source_id") == row.get("source_id")
            and identity.get("operation_id") == row.get("operation_id")
            and str(identity.get("method", "")).upper() == str(row.get("method", "")).upper()
            and identity.get("path") == row.get("path")
        )
    return [item for item in executions if matches(item)]


def _merge_execution(row: dict[str, Any], executions: list[dict[str, Any]]) -> None:
    if not executions:
        return
    statuses = [str(item.get("scenario_status", "")).lower() for item in executions]
    if any(status in {"failed", "broken"} for status in statuses):
        status = "failed"
    elif any(status == "skipped" for status in statuses):
        status = "skipped"
    elif statuses and all(status == "passed" for status in statuses):
        status = "passed"
    else:
        status = statuses[0] or "executed"
    row["execution_status"] = status
    row["dataset_id"] = _join_unique(item.get("dataset_id") for item in executions) or row.get("dataset_id", "")
    row["http_status_code"] = _join_unique(item.get("http_status_code") for item in executions)
    row["execution_id"] = _join_unique(item.get("execution_id") for item in executions)
    row["run_id"] = _join_unique(item.get("run_id") for item in executions)
    row["framework_version"] = _join_unique(item.get("framework_version") for item in executions) or row.get("framework_version", "")
    row["actual_result"] = _join_unique(
        f"HTTP {item.get('http_status_code')}; scenario {status}"
        if item.get("http_status_code") is not None
        else f"scenario {status}"
        for item in executions
    )
    row["assertion_result"] = "通过" if status == "passed" else ("未执行" if status == "not_run" else "不通过")
    row["failure_root_cause"] = _join_unique(
        item.get("failure_message") or item.get("error_message") for item in executions
    )
    row["failed_step"] = _join_unique(item.get("failed_step") for item in executions)
    row["input_data"] = _join_unique(_request_summary(item.get("request", {}) or {}) for item in executions)


def _expected_assertions(assertions: list[dict[str, Any]]) -> str:
    values = []
    for assertion in assertions:
        assertion_type = assertion.get("type")
        if assertion_type == "status_code":
            values.append(f"HTTP {assertion.get('expected')}")
        elif assertion_type == "schema":
            values.append("符合 OpenAPI schema")
        elif assertion_type == "jsonpath_equals":
            values.append(f"{assertion.get('jsonpath')}={assertion.get('expected')}")
    return "；".join(values)


def _request_summary(request: dict[str, Any]) -> str:
    parts = [str(value) for value in (request.get("method"), request.get("url")) if value]
    if request.get("params"):
        parts.append(f"params={request['params']}")
    if request.get("json") or request.get("data"):
        parts.append(f"body={request.get('json') or request.get('data')}")
    return " ".join(parts)


def _join_unique(values) -> str:
    result: list[str] = []
    for value in values:
        if value is None or value == "":
            continue
        text = str(value)
        if text not in result:
            result.append(text)
    return ",".join(result)
