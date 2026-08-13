"""Quality coverage report generation from strict Binding trace rows."""

from __future__ import annotations

import csv
from io import StringIO
from pathlib import Path
from typing import Any, Iterable

from bdd_framework.config.workspace import WorkspaceConfig, load_workspace_config
from bdd_framework.domain import ArtifactNames
from bdd_framework.infrastructure.files import atomic_write_text
from bdd_framework.openapi.index import OpenApiOperation


def write_trace_matrix_csv(
    rows: list[dict[str, Any]],
    path: Path | None = None,
    *,
    workspace: WorkspaceConfig | None = None,
) -> Path:
    """Atomically write operation trace rows with mutually exclusive instance status."""
    path = _quality_path(path, ArtifactNames.TRACE_MATRIX, workspace)
    fieldnames = [
        "requirement_id", "scenario_id", "scenario_instance_id", "example_index",
        "design_feature_file", "feature_file", "id", "title", "scenario_name",
        "scenario_tags", "automation_scope", "scope_reasons", "binding_status",
        "binding_file", "operation_sequence", "source_id", "operation_id", "method",
        "path", "openapi_file", "match_confidence", "match_reason", "execution_status",
        "scenario_final_status", "case_id", "dataset_id", "expected_result",
        "actual_result", "assertion_result", "failure_root_cause", "failed_step",
        "input_data", "quality_coverage", "http_status_code", "execution_id", "run_id",
        "framework_version", "schema_version", "unresolved",
    ]
    output = StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=fieldnames, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(_rows_with_final_status(rows))
    atomic_write_text(path, output.getvalue())
    return path


def write_coverage_summary(
    rows: list[dict[str, Any]],
    path: Path | None = None,
    *,
    workspace: WorkspaceConfig | None = None,
) -> Path:
    """Write design coverage and mutually exclusive API instance outcomes."""
    config = workspace or load_workspace_config()
    path = _quality_path(path, ArtifactNames.COVERAGE_SUMMARY, config)
    instances = _scenario_instances(rows)
    api_instances = _api_instances(instances)
    scenario_count = len(_scenario_ids(rows))
    operation_count = len(_operation_identities(rows))
    high_count = sum(1 for row in rows if row.get("match_confidence") == "high")
    medium_count = sum(1 for row in rows if row.get("match_confidence") == "medium")
    low_count = sum(1 for row in rows if row.get("match_confidence") == "low")
    e2e_pending_count = len({
        row["scenario_id"] for row in rows
        if row.get("scenario_id") and row.get("automation_scope") == "e2e_pending"
    })
    confirmed_count = len({
        row["scenario_id"] for row in rows
        if row.get("scenario_id") and row.get("binding_status") == "confirmed"
    })
    unresolved_count = len({
        row["scenario_id"] for row in rows
        if row.get("scenario_id") and row.get("binding_status") in {"candidate", "blocked"}
    })
    content = f"""# AI-BDD 质量覆盖报告

{_report_identity(config, rows)}

## 1. 覆盖概览

| 指标 | 数量 |
| --- | --- |
| 设计态 BDD Scenario ID | {scenario_count} |
| API/API-indirect 场景实例 | {len(api_instances)} |
| 已确认 API Binding 场景 | {confirmed_count} |
| 待评审/阻塞 Binding 场景 | {unresolved_count} |
| E2E 待接入场景 | {e2e_pending_count} |
| 匹配 OpenAPI operation 数 | {operation_count} |
| 高置信匹配 | {high_count} |
| 中置信匹配 | {medium_count} |
| 低置信匹配 | {low_count} |
| 最终通过场景实例 | {_instance_status_count(api_instances, 'passed')} |
| 最终失败场景实例 | {_instance_status_count(api_instances, 'failed')} |
| 跳过场景实例 | {_instance_status_count(api_instances, 'skipped')} |
| 未执行场景实例 | {_instance_status_count(api_instances, 'not_run')} |
| 部分执行场景实例 | {_instance_status_count(api_instances, 'incomplete')} |

## 2. 统计口径

- Scenario ID 统计设计覆盖；Scenario Instance 按 Scenario Outline example 独立统计执行结果。
- 场景实例最终状态互斥：失败/损坏优先，其次跳过；全部 operation 通过才是 `passed`；通过与未执行混合为 `incomplete`。
- HTTP 请求成功但后续断言失败统计为 `failed`。
- `e2e_pending` 不计入接口自动化通过或失败。

## 3. 追踪矩阵

详见 `{ArtifactNames.TRACE_MATRIX}`。
"""
    atomic_write_text(path, content)
    return path


def write_execution_report_md(
    rows: list[dict[str, Any]],
    path: Path | None = None,
    *,
    workspace: WorkspaceConfig | None = None,
) -> Path:
    """Write one human-readable result row per scenario instance."""
    config = workspace or load_workspace_config()
    path = _quality_path(path, ArtifactNames.HUMAN_REPORT, config)
    instances = _scenario_instances(rows)
    api_instances = _api_instances(instances)
    table_rows = "\n".join(
        "| {instance} | {scenario} | {example} | {title} | {status} | {operations} | {root} |".format(
            instance=_md(item["scenario_instance_id"]),
            scenario=_md(item["scenario_id"]),
            example=_md(item["example_index"]),
            title=_md(item["title"]),
            status=_md(item["final_status"]),
            operations=item["operation_count"],
            root=_md(item["failure_root_cause"]),
        )
        for item in instances
    )
    content = f"""# AI-BDD 执行结果报告

{_report_identity(config, rows)}

## 1. 场景实例总览

| 指标 | 数量 |
| --- | --- |
| 设计态 Scenario ID | {len(_scenario_ids(rows))} |
| API 场景实例 | {len(api_instances)} |
| 通过实例 | {_instance_status_count(api_instances, 'passed')} |
| 失败实例 | {_instance_status_count(api_instances, 'failed')} |
| 跳过实例 | {_instance_status_count(api_instances, 'skipped')} |
| 未执行实例 | {_instance_status_count(api_instances, 'not_run')} |
| 部分执行实例 | {_instance_status_count(api_instances, 'incomplete')} |
| E2E 待接入实例 | {_instance_status_count(instances, 'e2e_pending')} |

## 2. 场景实例明细

| Instance ID | Scenario ID | Example | 标题 | 最终状态 | Operation 数 | 失败根因 |
| --- | --- | ---: | --- | --- | ---: | --- |
{table_rows}

Operation 级请求、响应、断言和 Execution ID 详见 `{ArtifactNames.TRACE_MATRIX}`。
"""
    atomic_write_text(path, content)
    return path


def write_failed_cases_md(
    rows: list[dict[str, Any]],
    path: Path | None = None,
    *,
    workspace: WorkspaceConfig | None = None,
) -> Path:
    """Write one failure aggregation row per failed scenario instance."""
    config = workspace or load_workspace_config()
    path = _quality_path(path, ArtifactNames.FAILED_CASES, config)
    failed_instances = [item for item in _scenario_instances(rows) if item["final_status"] == "failed"]
    table_rows = "\n".join(
        "| {instance} | {scenario} | {title} | {step} | {root} |".format(
            instance=_md(item["scenario_instance_id"]),
            scenario=_md(item["scenario_id"]),
            title=_md(item["title"]),
            step=_md(item["failed_step"]),
            root=_md(item["failure_root_cause"]),
        )
        for item in failed_instances
    )
    content = f"""# AI-BDD 失败用例聚合

{_report_identity(config, rows)}

失败场景实例数：{len(failed_instances)}

| Instance ID | Scenario ID | 标题 | 失败步骤 | 失败结果根因 |
| --- | --- | --- | --- | --- |
{table_rows}
"""
    atomic_write_text(path, content)
    return path


def write_unified_report(
    rows: list[dict[str, Any]],
    operations: list[OpenApiOperation],
    path: Path | None = None,
    *,
    workspace: WorkspaceConfig | None = None,
) -> Path:
    """Write a strict, operation-qualified Requirement-to-Execution dashboard."""
    config = workspace or load_workspace_config()
    path = _quality_path(path, ArtifactNames.UNIFIED_REPORT, config)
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
    instances = _scenario_instances(rows)
    api_instances = _api_instances(instances)
    final_by_instance = {
        item["scenario_instance_id"]: item["final_status"] for item in instances
    }
    trace_rows = "\n".join(
        "| {requirement} | {instance} | {scope} | {binding} | {sequence} | "
        "{source} / {operation} / {method} / {path} | {case} | {dataset} | "
        "{execution} | {operation_status} | {final_status} |".format(
            requirement=_md(row.get("requirement_id")),
            instance=_md(_scenario_instance_id(row)),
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
            operation_status=_md(row.get("execution_status")),
            final_status=_md(final_by_instance.get(_scenario_instance_id(row))),
        )
        for row in rows
    )
    operation_rows = "\n".join(
        f"| {_md(operation.source_id)} | {_md(operation.operation_id)} | "
        f"{_md(operation.method)} | {_md(operation.path)} | {_md(','.join(operation.tags))} |"
        for operation in operations
    )
    content = f"""# AI-BDD 统一质量报告

{_report_identity(config, rows)}

## 1. 总览

| 指标 | 数量 |
| --- | --- |
| 具备稳定 Scenario ID 的设计场景 | {len(scenario_ids)} |
| API/API-indirect 场景 | {len(api_ids)} |
| API/API-indirect 场景实例 | {len(api_instances)} |
| 已确认 Binding 场景 | {len(confirmed_ids)} |
| 待评审或阻塞 Binding 场景 | {len(pending_ids)} |
| E2E 待接入场景 | {len(e2e_ids)} |
| Binding operation identity 数 | {len(_operation_identities(rows))} |
| OpenAPI operation identity 总数 | {len(operations)} |
| 最终通过场景实例 | {_instance_status_count(api_instances, 'passed')} |
| 最终失败场景实例 | {_instance_status_count(api_instances, 'failed')} |
| 部分执行场景实例 | {_instance_status_count(api_instances, 'incomplete')} |
| 缺失 Scenario ID 的追踪行 | {sum(1 for row in rows if not row.get('scenario_id'))} |

## 2. 严格追踪链

| Requirement | Scenario Instance | Scope | Binding | Sequence | Operation Identity | Case | Dataset | Execution ID | Operation Status | Final Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
{trace_rows}

## 3. OpenAPI Operation 清单

| Source ID | Operation ID | Method | Path | Tags |
| --- | --- | --- | --- | --- |
{operation_rows}

## 4. 关联口径

- Binding 与 Execution 只按 `scenario_id + operation_sequence + source_id + operation_id + method + path + case_id + dataset_id` 关联。
- 不使用场景名、case 标题或 operationId 单字段进行模糊合并。
- Scenario Outline 的每个 example 是独立 Scenario Instance；最终状态按实例互斥归并。
- Case 不嵌入响应 Schema；运行时由 openapi-core 从外置原始 OpenAPI 文档校验请求和响应。
- `e2e_pending` 独立统计，不转换为接口断言。
"""
    atomic_write_text(path, content)
    return path


def _md(value: Any) -> str:
    return str(value or "").replace("|", "\\|").replace("\n", " ")


def _report_identity(config: WorkspaceConfig, rows: list[dict[str, Any]]) -> str:
    run_ids = sorted({str(row.get("run_id")) for row in rows if row.get("run_id")})
    run_id = run_ids[0] if len(run_ids) == 1 else "未形成单一 run"
    return "\n".join((
        f"- 项目：{config.model.workspace.project_name}",
        f"- 需求：{config.model.workspace.requirement_name}",
        f"- 环境：{config.model.environment.name}（{config.model.environment.kind}）",
        f"- run_id：{run_id}",
    ))


def _quality_path(path: Path | None, name: str, workspace: WorkspaceConfig | None) -> Path:
    if path is not None:
        return path
    return (workspace or load_workspace_config()).quality_report_dir() / name


def _scenario_instance_id(row: dict[str, Any]) -> str:
    explicit = str(row.get("scenario_instance_id") or "")
    if explicit:
        return explicit
    scenario_id = str(row.get("scenario_id") or "")
    example_index = row.get("example_index")
    if example_index not in (None, ""):
        return f"{scenario_id}#example-{int(example_index):03d}"
    return scenario_id


def _scenario_instances(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        instance_id = _scenario_instance_id(row)
        if instance_id:
            grouped.setdefault(instance_id, []).append(row)
    result: list[dict[str, Any]] = []
    for instance_id, items in grouped.items():
        first = items[0]
        statuses = {str(item.get("execution_status") or "not_run") for item in items}
        result.append({
            "scenario_instance_id": instance_id,
            "scenario_id": str(first.get("scenario_id") or ""),
            "example_index": first.get("example_index", ""),
            "title": first.get("title") or first.get("scenario_name") or "",
            "automation_scope": str(first.get("automation_scope") or ""),
            "final_status": _final_status(statuses),
            "operation_count": sum(1 for item in items if item.get("operation_id")),
            "failure_root_cause": _join_values(item.get("failure_root_cause") for item in items),
            "failed_step": _join_values(item.get("failed_step") for item in items),
        })
    return sorted(result, key=lambda item: item["scenario_instance_id"])


def _final_status(statuses: set[str]) -> str:
    if "e2e_pending" in statuses:
        return "e2e_pending"
    if statuses & {"failed", "broken"}:
        return "failed"
    if "skipped" in statuses:
        return "skipped"
    if statuses == {"passed"}:
        return "passed"
    if statuses <= {"not_run"}:
        return "not_run"
    return "incomplete"


def _rows_with_final_status(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    final = {item["scenario_instance_id"]: item["final_status"] for item in _scenario_instances(rows)}
    return [{
        **row,
        "scenario_instance_id": _scenario_instance_id(row),
        "scenario_final_status": final.get(_scenario_instance_id(row), ""),
    } for row in rows]


def _instance_status_count(instances: list[dict[str, Any]], status: str) -> int:
    return sum(1 for item in instances if item["final_status"] == status)


def _scenario_status_count(rows: list[dict[str, Any]], status: str) -> int:
    """Backward-compatible helper with scenario-instance, mutually exclusive semantics."""
    return _instance_status_count(_scenario_instances(rows), status)


def _api_instances(instances: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [item for item in instances if item["automation_scope"] in {"api", "api_indirect"}]


def _join_values(values: Iterable[Any]) -> str:
    result: list[str] = []
    for value in values:
        text = str(value or "")
        if text and text not in result:
            result.append(text)
    return "；".join(result)


def _scenario_ids(rows: list[dict[str, Any]]) -> set[str]:
    return {str(row["scenario_id"]) for row in rows if row.get("scenario_id")}


def _operation_identities(rows: list[dict[str, Any]]) -> set[tuple[str, str, str, str]]:
    return {
        (str(row["source_id"]), str(row["operation_id"]), str(row["method"]).upper(), str(row["path"]))
        for row in rows
        if all(row.get(key) for key in ("source_id", "operation_id", "method", "path"))
    }
