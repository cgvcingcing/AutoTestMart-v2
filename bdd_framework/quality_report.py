"""Quality coverage report generation."""

import csv
from pathlib import Path
from typing import Any

from bdd_framework.case_loader import find_case, get_dataset_for_case, load_cases, load_datasets
from bdd_framework.paths import QUALITY_REPORT_DIR
from bdd_framework.yaml_utils import load_yaml


def write_trace_matrix_csv(rows: list[dict[str, Any]], path: Path | None = None) -> Path:
    """Write trace matrix rows to CSV."""
    path = path or QUALITY_REPORT_DIR / "scenario_api_trace_matrix.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "requirement_id",
        "scenario_id",
        "design_feature_file",
        "feature_file",
        "id",
        "title",
        "scenario_name",
        "scenario_tags",
        "automation_scope",
        "scope_reasons",
        "binding_status",
        "binding_file",
        "operation_sequence",
        "operation_id",
        "method",
        "path",
        "openapi_file",
        "match_confidence",
        "match_reason",
        "execution_status",
        "case_id",
        "dataset_id",
        "expected_result",
        "actual_result",
        "assertion_result",
        "failure_root_cause",
        "failed_step",
        "input_data",
        "quality_coverage",
        "http_status_code",
        "unresolved",
    ]
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    return path


def merge_execution_summary(rows: list[dict[str, Any]], path: Path | None = None) -> list[dict[str, Any]]:
    """Merge behave execution summary into trace matrix rows."""
    path = path or QUALITY_REPORT_DIR / "behave_execution_summary.yaml"
    if not path.exists():
        return rows

    summary = load_yaml(path)
    executions = summary.get("executions", [])
    execution_lookup = _ExecutionLookup(executions)
    for row in rows:
        matched = execution_lookup.match(row.get("scenario_name", ""), row.get("operation_id", ""))
        if matched:
            status = _merged_status(matched)
            row["execution_status"] = status
            row["case_id"] = _join_unique(item.get("case_id") for item in matched)
            row["dataset_id"] = _join_unique(item.get("dataset_id") for item in matched)
            row["http_status_code"] = _join_unique(item.get("http_status_code") for item in matched)
            row["id"] = row.get("dataset_id") or row.get("requirement_id") or row.get("scenario_name", "")
            row["title"] = row.get("scenario_name", "")
            row["expected_result"] = _expected_result(matched, row, execution_lookup)
            row["actual_result"] = _actual_result(matched, status)
            row["assertion_result"] = "通过" if status == "passed" else ("未执行" if status == "not_run" else "不通过")
            row["failure_root_cause"] = _join_unique(item.get("failure_message") for item in matched)
            row["failed_step"] = _join_unique(item.get("failed_step") for item in matched)
            row["input_data"] = _join_unique(_input_data(item, execution_lookup) for item in matched)
            row["quality_coverage"] = _quality_coverage(matched, row, execution_lookup)
    return rows


def normalize_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Fill human-readable report fields for rows without execution records."""
    for row in rows:
        row.setdefault("execution_status", "not_run")
        row.setdefault("case_id", "")
        row.setdefault("dataset_id", "")
        row.setdefault("http_status_code", "")
        row.setdefault("id", row.get("requirement_id") or row.get("scenario_name", ""))
        row.setdefault("title", row.get("scenario_name", ""))
        row.setdefault("expected_result", "")
        row.setdefault("actual_result", "未执行")
        row.setdefault("assertion_result", "未执行")
        row.setdefault("failure_root_cause", "")
        row.setdefault("failed_step", "")
        row.setdefault("input_data", "")
        row.setdefault("quality_coverage", row.get("match_confidence", ""))
    return rows


def _same_scenario(matrix_name: str, execution_name: str) -> bool:
    """Return whether a matrix scenario and a behave execution scenario match."""
    return matrix_name in _scenario_keys(execution_name)


def _scenario_keys(execution_name: str) -> list[str]:
    """Return lookup keys for a Behave scenario execution name."""
    if not execution_name:
        return []
    keys = [execution_name]
    if " -- @" in execution_name:
        keys.append(execution_name.split(" -- @", 1)[0])
    return list(dict.fromkeys(keys))


def _same_operation(operation_id: str, case_id: str) -> bool:
    """Return whether an execution case maps to the matrix operation."""
    if not operation_id or not case_id:
        return False
    try:
        case, _ = find_case(case_id)
    except KeyError:
        return False
    return case.get("openapi", {}).get("operation_id") == operation_id


class _ExecutionLookup:
    """Cached lookup for merging execution records into trace rows."""

    def __init__(self, executions: list[dict[str, Any]]):
        self.executions = executions if isinstance(executions, list) else []
        self.cases = load_cases()
        self.datasets = load_datasets()
        self.case_cache: dict[str, dict[str, Any] | None] = dict(self.cases)
        self.dataset_cache: dict[tuple[str, str], dict[str, Any]] = {}
        self.executions_by_scenario: dict[str, list[dict[str, Any]]] = {}
        for execution in self.executions:
            for key in _scenario_keys(str(execution.get("scenario", ""))):
                self.executions_by_scenario.setdefault(key, []).append(execution)

    def match(self, scenario_name: str, operation_id: str) -> list[dict[str, Any]]:
        if not scenario_name or not operation_id:
            return []
        return [
            execution
            for execution in self.executions_by_scenario.get(scenario_name, [])
            if self.same_operation(operation_id, str(execution.get("case_id", "")))
        ]

    def same_operation(self, operation_id: str, case_id: str) -> bool:
        if not operation_id or not case_id:
            return False
        case = self.case_for_id(case_id)
        if not case:
            return False
        return case.get("openapi", {}).get("operation_id") == operation_id

    def case_for_id(self, case_id: str) -> dict[str, Any] | None:
        if not case_id:
            return None
        if case_id not in self.case_cache:
            try:
                case, _ = find_case(case_id)
            except KeyError:
                case = None
            self.case_cache[case_id] = case
        return self.case_cache.get(case_id)

    def dataset_for_execution(self, execution: dict[str, Any]) -> dict[str, Any]:
        case_id = str(execution.get("case_id") or "")
        dataset_id = str(execution.get("dataset_id") or "")
        if not case_id or not dataset_id:
            return {}
        key = (case_id, dataset_id)
        if key not in self.dataset_cache:
            dataset = self.datasets.get(dataset_id)
            if dataset is None:
                case = self.case_for_id(case_id)
                if case:
                    try:
                        dataset = get_dataset_for_case(dataset_id, case)
                    except Exception:
                        dataset = {}
                else:
                    dataset = {}
            self.dataset_cache[key] = dataset if isinstance(dataset, dict) else {}
        return self.dataset_cache[key]


def _merged_status(executions: list[dict[str, Any]]) -> str:
    statuses = [str(item.get("scenario_status") or "").lower() for item in executions]
    if not statuses:
        return "not_run"
    if any(status == "failed" for status in statuses):
        return "failed"
    if any(status == "broken" for status in statuses):
        return "broken"
    if any(status == "skipped" for status in statuses):
        return "skipped"
    if all(status == "passed" for status in statuses):
        return "passed"
    return statuses[0] or "executed"


def _join_unique(values) -> str:
    normalized = []
    for value in values:
        if value is None or value == "":
            continue
        text = str(value)
        if text not in normalized:
            normalized.append(text)
    return ",".join(normalized)


def _expected_result(
    executions: list[dict[str, Any]],
    row: dict[str, Any],
    lookup: _ExecutionLookup | None = None,
) -> str:
    values = []
    for item in executions:
        dataset = _dataset_for_execution(item, lookup)
        explicit = dataset.get("expected_result")
        if explicit:
            values.append(str(explicit))
            continue
        status_code = dataset.get("expected_status_code")
        if status_code is not None:
            values.append(f"HTTP {status_code}")
    return _join_unique(values) or row.get("expected_result", "")


def _actual_result(executions: list[dict[str, Any]], status: str) -> str:
    values = []
    for item in executions:
        http_status = item.get("http_status_code")
        if http_status is not None:
            values.append(f"HTTP {http_status}; scenario {status}")
        else:
            values.append(f"scenario {status}")
    return _join_unique(values)


def _quality_coverage(
    executions: list[dict[str, Any]],
    row: dict[str, Any],
    lookup: _ExecutionLookup | None = None,
) -> str:
    values = []
    for item in executions:
        dataset = _dataset_for_execution(item, lookup)
        values.append(dataset.get("coverage") or dataset.get("_method"))
    return _join_unique(values) or row.get("match_confidence", "")


def _input_data(execution: dict[str, Any], lookup: _ExecutionLookup | None = None) -> str:
    dataset = _dataset_for_execution(execution, lookup)
    summary = dataset.get("input_summary")
    if summary:
        return str(summary)

    request = execution.get("request") or {}
    method = request.get("method", "")
    url = request.get("url", "")
    params = request.get("params")
    body = request.get("json") or request.get("data")
    parts = [part for part in (method, url) if part]
    if params:
        parts.append(f"params={params}")
    if body:
        parts.append(f"body={body}")
    return " ".join(str(part) for part in parts)


def _dataset_for_execution(execution: dict[str, Any], lookup: _ExecutionLookup | None = None) -> dict[str, Any]:
    if lookup is not None:
        return lookup.dataset_for_execution(execution)

    case_id = execution.get("case_id")
    dataset_id = execution.get("dataset_id")
    if not case_id or not dataset_id:
        return {}
    try:
        case, _ = find_case(case_id)
        dataset = get_dataset_for_case(dataset_id, case)
    except Exception:
        return {}
    return dataset if isinstance(dataset, dict) else {}


def write_coverage_summary(rows: list[dict[str, Any]], path: Path | None = None) -> Path:
    """Write a lightweight Markdown coverage summary."""
    path = path or QUALITY_REPORT_DIR / "coverage_summary.md"
    path.parent.mkdir(parents=True, exist_ok=True)

    scenario_count = len({row.get("scenario_id") or row["scenario_name"] for row in rows})
    operation_count = len({row["operation_id"] for row in rows if row.get("operation_id")})
    high_count = sum(1 for row in rows if row["match_confidence"] == "high")
    medium_count = sum(1 for row in rows if row["match_confidence"] == "medium")
    low_count = sum(1 for row in rows if row["match_confidence"] == "low")
    passed_count = _scenario_status_count(rows, "passed")
    failed_count = _scenario_status_count(rows, "failed")
    skipped_count = _scenario_status_count(rows, "skipped")
    not_run_count = _scenario_status_count(rows, "not_run")
    e2e_pending_count = len(
        {row.get("scenario_id") or row.get("scenario_name") for row in rows if row.get("automation_scope") == "e2e_pending"}
    )
    confirmed_count = len(
        {row.get("scenario_id") or row.get("scenario_name") for row in rows if row.get("binding_status") == "confirmed"}
    )
    unresolved_count = len(
        {
            row.get("scenario_id") or row.get("scenario_name")
            for row in rows
            if row.get("binding_status") in {"candidate", "blocked"}
        }
    )

    content = f"""# AI-BDD 质量覆盖报告

## 1. 覆盖概览

| 指标 | 数量 |
| --- | --- |
| 设计态 BDD 场景数 | {scenario_count} |
| 已确认 API Binding 场景 | {confirmed_count} |
| 待评审/阻塞 Binding 场景 | {unresolved_count} |
| E2E 待接入场景 | {e2e_pending_count} |
| 匹配 OpenAPI operation 数 | {operation_count} |
| 高置信匹配 | {high_count} |
| 中置信匹配 | {medium_count} |
| 低置信匹配 | {low_count} |
| 最终通过场景 | {passed_count} |
| 最终失败场景 | {failed_count} |
| 跳过场景 | {skipped_count} |
| 未执行场景 | {not_run_count} |

## 2. 说明

- 本报告由 `scripts/generate_quality_report.py` 生成。
- 当前版本用于验证 BDD 场景与 OpenAPI operation 的追踪关系，并合并 behave 最终场景状态。
- `passed` 仅表示场景最终通过；HTTP 请求成功但后续断言失败会统计为 `failed`。
- `e2e_pending` 不计入接口自动化通过或失败，且不会被转换为接口断言。

## 3. 追踪矩阵

详见 `scenario_api_trace_matrix.csv`。
"""
    path.write_text(content, encoding="utf-8")
    return path


def write_execution_report_md(rows: list[dict[str, Any]], path: Path | None = None) -> Path:
    """Write a human-readable execution report."""
    path = path or QUALITY_REPORT_DIR / "human_execution_report.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    total = len({row.get("scenario_id") or row.get("scenario_name") for row in rows})
    passed = _scenario_status_count(rows, "passed")
    failed = _scenario_status_count(rows, "failed")
    skipped = _scenario_status_count(rows, "skipped")
    not_run = _scenario_status_count(rows, "not_run")
    table_rows = "\n".join(
        "| {id} | {title} | {expected} | {actual} | {assertion} | {root} | {input_data} | {coverage} |".format(
            id=_md(row.get("id", "")),
            title=_md(row.get("title", "")),
            expected=_md(row.get("expected_result", "")),
            actual=_md(row.get("actual_result", "")),
            assertion=_md(row.get("assertion_result", "")),
            root=_md(row.get("failure_root_cause", "")),
            input_data=_md(row.get("input_data", "")),
            coverage=_md(row.get("quality_coverage", "")),
        )
        for row in rows
    )
    content = f"""# AI-BDD 执行结果报告

## 1. 总览

| 指标 | 数量 |
| --- | --- |
| 场景总数 | {total} |
| 通过 | {passed} |
| 失败 | {failed} |
| 跳过 | {skipped} |
| 未执行 | {not_run} |

## 2. 执行明细

| ID | 标题名称 | 预期结果 | 实际结果 | 断言结果 | 失败结果根因 | 输入的数据 | 质量覆盖 |
| --- | --- | --- | --- | --- | --- | --- | --- |
{table_rows}
"""
    path.write_text(content, encoding="utf-8")
    return path


def write_failed_cases_md(rows: list[dict[str, Any]], path: Path | None = None) -> Path:
    """Write failed case aggregation."""
    path = path or QUALITY_REPORT_DIR / "failed_cases.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    failed_rows = [row for row in rows if row.get("execution_status") == "failed"]
    if failed_rows:
        table_rows = "\n".join(
            "| {id} | {title} | {actual} | {step} | {root} | {input_data} |".format(
                id=_md(row.get("id", "")),
                title=_md(row.get("title", "")),
                actual=_md(row.get("actual_result", "")),
                step=_md(row.get("failed_step", "")),
                root=_md(row.get("failure_root_cause", "")),
                input_data=_md(row.get("input_data", "")),
            )
            for row in failed_rows
        )
    else:
        table_rows = ""
    content = f"""# AI-BDD 失败用例聚合

失败用例数：{len(failed_rows)}

| ID | 标题名称 | 实际结果 | 失败步骤 | 失败结果根因 | 输入的数据 |
| --- | --- | --- | --- | --- | --- |
{table_rows}
"""
    path.write_text(content, encoding="utf-8")
    return path


def _md(value: Any) -> str:
    return str(value or "").replace("|", "\\|").replace("\n", " ")


def _scenario_status_count(rows: list[dict[str, Any]], status: str) -> int:
    return len(
        {
            row.get("scenario_id") or row.get("scenario_name")
            for row in rows
            if row.get("execution_status") == status
        }
    )
