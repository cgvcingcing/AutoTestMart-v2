"""Quality coverage report generation from strict Binding trace rows."""

import csv
from pathlib import Path
from typing import Any

from bdd_framework.config.workspace import WorkspaceConfig, load_workspace_config
from bdd_framework.domain import ArtifactNames
from bdd_framework.openapi.index import OpenApiOperation


def write_trace_matrix_csv(
    rows: list[dict[str, Any]], path: Path | None = None, *, workspace: WorkspaceConfig | None = None
) -> Path:
    """Write trace matrix rows to CSV."""
    path = _quality_path(path, ArtifactNames.TRACE_MATRIX, workspace)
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
        "source_id",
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
        "execution_id",
        "framework_version",
        "schema_version",
        "unresolved",
    ]
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    return path


def write_coverage_summary(
    rows: list[dict[str, Any]], path: Path | None = None, *, workspace: WorkspaceConfig | None = None
) -> Path:
    """Write a lightweight Markdown coverage summary."""
    path = _quality_path(path, ArtifactNames.COVERAGE_SUMMARY, workspace)
    path.parent.mkdir(parents=True, exist_ok=True)

    scenario_count = len(_scenario_ids(rows))
    operation_count = len(_operation_identities(rows))
    high_count = sum(1 for row in rows if row["match_confidence"] == "high")
    medium_count = sum(1 for row in rows if row["match_confidence"] == "medium")
    low_count = sum(1 for row in rows if row["match_confidence"] == "low")
    passed_count = _scenario_status_count(rows, "passed")
    failed_count = _scenario_status_count(rows, "failed")
    skipped_count = _scenario_status_count(rows, "skipped")
    not_run_count = _scenario_status_count(rows, "not_run")
    e2e_pending_count = len(
        {row["scenario_id"] for row in rows if row.get("scenario_id") and row.get("automation_scope") == "e2e_pending"}
    )
    confirmed_count = len(
        {row["scenario_id"] for row in rows if row.get("scenario_id") and row.get("binding_status") == "confirmed"}
    )
    unresolved_count = len(
        {
            row["scenario_id"]
            for row in rows
            if row.get("scenario_id") and row.get("binding_status") in {"candidate", "blocked"}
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

- 本报告由统一 CLI 的 `report` 命令生成。
- 当前版本使用完整 operation identity 合并 Binding 与执行记录，不再使用场景名或 case 名模糊匹配。
- `passed` 仅表示场景最终通过；HTTP 请求成功但后续断言失败会统计为 `failed`。
- `e2e_pending` 不计入接口自动化通过或失败，且不会被转换为接口断言。

## 3. 追踪矩阵

详见 `{ArtifactNames.TRACE_MATRIX}`。
"""
    path.write_text(content, encoding="utf-8")
    return path


def write_execution_report_md(
    rows: list[dict[str, Any]], path: Path | None = None, *, workspace: WorkspaceConfig | None = None
) -> Path:
    """Write a human-readable execution report."""
    path = _quality_path(path, ArtifactNames.HUMAN_REPORT, workspace)
    path.parent.mkdir(parents=True, exist_ok=True)
    total = len(_scenario_ids(rows))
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


def write_failed_cases_md(
    rows: list[dict[str, Any]], path: Path | None = None, *, workspace: WorkspaceConfig | None = None
) -> Path:
    """Write failed case aggregation."""
    path = _quality_path(path, ArtifactNames.FAILED_CASES, workspace)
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


def write_unified_report(
    rows: list[dict[str, Any]],
    operations: list[OpenApiOperation],
    path: Path | None = None,
    *,
    workspace: WorkspaceConfig | None = None,
) -> Path:
    """Write a strict, operation-qualified Requirement-to-Execution dashboard."""
    path = _quality_path(path, ArtifactNames.UNIFIED_REPORT, workspace)
    path.parent.mkdir(parents=True, exist_ok=True)
    scenario_ids = _scenario_ids(rows)
    api_ids = {
        row["scenario_id"] for row in rows
        if row.get("scenario_id") and row.get("automation_scope") in {"api", "api_indirect"}
    }
    confirmed_ids = {
        row["scenario_id"] for row in rows
        if row.get("scenario_id") and row.get("binding_status") == "confirmed"
    }
    pending_ids = {
        row["scenario_id"] for row in rows
        if row.get("scenario_id") and row.get("binding_status") in {"candidate", "blocked"}
    }
    e2e_ids = {
        row["scenario_id"] for row in rows
        if row.get("scenario_id") and row.get("automation_scope") == "e2e_pending"
    }
    trace_rows = "\n".join(
        "| {requirement} | {scenario} | {scope} | {binding} | {sequence} | "
        "{source} / {operation} / {method} / {path} | {case} | {dataset} | {execution} | {status} |".format(
            requirement=_md(row.get("requirement_id")),
            scenario=_md(row.get("scenario_id")),
            scope=_md(row.get("automation_scope")),
            binding=_md(row.get("binding_status")),
            sequence=_md(row.get("operation_sequence")),
            source=_md(row.get("source_id")),
            operation=_md(row.get("operation_id")),
            method=_md(row.get("method")),
            path=_md(row.get("path")),
            case=_md(row.get("case_id")),
            dataset=_md(row.get("dataset_id")),
            execution=_md(row.get("execution_id")),
            status=_md(row.get("execution_status")),
        )
        for row in rows
    )
    operation_rows = "\n".join(
        f"| {_md(operation.source_id)} | {_md(operation.operation_id)} | "
        f"{_md(operation.method)} | {_md(operation.path)} | {_md(','.join(operation.tags))} |"
        for operation in operations
    )
    content = f"""# AI-BDD 统一质量报告

## 1. 总览

| 指标 | 数量 |
| --- | --- |
| 具备稳定 Scenario ID 的设计场景 | {len(scenario_ids)} |
| API/API-indirect 场景 | {len(api_ids)} |
| 已确认 Binding 场景 | {len(confirmed_ids)} |
| 待评审或阻塞 Binding 场景 | {len(pending_ids)} |
| E2E 待接入场景 | {len(e2e_ids)} |
| Binding operation identity 数 | {len(_operation_identities(rows))} |
| OpenAPI operation identity 总数 | {len(operations)} |
| 最终通过场景 | {_scenario_status_count(rows, 'passed')} |
| 最终失败场景 | {_scenario_status_count(rows, 'failed')} |
| 缺失 Scenario ID 的追踪行 | {sum(1 for row in rows if not row.get('scenario_id'))} |

## 2. 严格追踪链

| Requirement | Scenario ID | Scope | Binding | Sequence | Operation Identity | Case | Dataset | Execution ID | Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
{trace_rows}

## 3. OpenAPI Operation 清单

| Source ID | Operation ID | Method | Path | Tags |
| --- | --- | --- | --- | --- |
{operation_rows}

## 4. 关联口径

- Binding 与 Execution 只按 `scenario_id + operation_sequence + source_id + operation_id + method + path + case_id + dataset_id` 关联。
- 不使用场景名、case 标题或 operationId 单字段进行模糊合并。
- Case 不嵌入响应 Schema；运行时由 openapi-core 从外置原始 OpenAPI 文档校验请求和响应。
- `e2e_pending` 独立统计，不转换为 API 通过或失败。
"""
    path.write_text(content, encoding="utf-8")
    return path


def _md(value: Any) -> str:
    return str(value or "").replace("|", "\\|").replace("\n", " ")


def _quality_path(
    path: Path | None,
    name: str,
    workspace: WorkspaceConfig | None,
) -> Path:
    if path is not None:
        return path
    return (workspace or load_workspace_config()).quality_report_dir() / name


def _scenario_status_count(rows: list[dict[str, Any]], status: str) -> int:
    return len(
        {
            row["scenario_id"]
            for row in rows
            if row.get("scenario_id") and row.get("execution_status") == status
        }
    )


def _scenario_ids(rows: list[dict[str, Any]]) -> set[str]:
    return {str(row["scenario_id"]) for row in rows if row.get("scenario_id")}


def _operation_identities(rows: list[dict[str, Any]]) -> set[tuple[str, str, str, str]]:
    return {
        (str(row["source_id"]), str(row["operation_id"]), str(row["method"]).upper(), str(row["path"]))
        for row in rows
        if all(row.get(key) for key in ("source_id", "operation_id", "method", "path"))
    }
