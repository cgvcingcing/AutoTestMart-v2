"""Generate the unified Requirement-to-Execution AI-BDD dashboard."""

import argparse
import csv
import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from bdd_framework.artifact_config import output_quality_report_dir
from bdd_framework.generation_manifest import record_generated
from bdd_framework.openapi_index import build_operation_index
from bdd_framework.workspace_config import configure_workspace


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate unified AI-BDD quality dashboard.")
    parser.add_argument("--config", help="Absolute path to the external workspace config.")
    parser.add_argument("--project-fixtures", action="store_true", help="Use repository fixtures explicitly.")
    args = parser.parse_args()
    configure_workspace(args.config, project_fixtures=args.project_fixtures)

    quality_dir = output_quality_report_dir()
    operations = build_operation_index()
    trace_rows = _read_csv(quality_dir / "requirement_execution_trace_matrix.csv")
    scenario_keys = {row.get("scenario_id") or row.get("scenario_name") for row in trace_rows}
    confirmed = {row.get("scenario_id") for row in trace_rows if row.get("binding_status") == "confirmed"}
    candidate = {
        row.get("scenario_id")
        for row in trace_rows
        if row.get("binding_status") in {"candidate", "blocked"}
    }
    e2e_pending = {row.get("scenario_id") for row in trace_rows if row.get("automation_scope") == "e2e_pending"}
    api_scenarios = {
        row.get("scenario_id")
        for row in trace_rows
        if row.get("automation_scope") in {"api", "api_indirect"}
    }
    content = f"""# AI-BDD 统一质量报告

## 1. 总览

| 指标 | 数量 |
| --- | --- |
| 设计态业务场景 | {len(scenario_keys)} |
| API/API-indirect 场景 | {len(api_scenarios)} |
| 已确认 Binding 场景 | {len(confirmed)} |
| 待评审或阻塞 Binding 场景 | {len(candidate)} |
| E2E 待接入场景 | {len(e2e_pending)} |
| Binding 绑定 operation 数 | {len({row.get('operation_id') for row in trace_rows if row.get('operation_id')})} |
| OpenAPI operation 总数 | {len(operations)} |
| 最终通过场景 | {_scenario_status_count(trace_rows, 'passed')} |
| 最终失败场景 | {_scenario_status_count(trace_rows, 'failed')} |
| 未执行 API 场景 | {_scenario_status_count(trace_rows, 'not_run', scopes={'api', 'api_indirect'})} |

说明：`e2e_pending` 独立统计，不计入接口自动化通过或失败。

## 2. 端到端追踪链

| Requirement | Design Scenario | Scope | Binding | Operations | Case/Dataset | Execution |
| --- | --- | --- | --- | --- | --- | --- |
{_trace_rows(trace_rows)}

## 3. OpenAPI Operation 清单

| operationId | method | path | tags |
| --- | --- | --- | --- |
{_operation_rows(operations)}

## 4. 报告产物

- `coverage_summary.md`：设计态、Binding 与执行覆盖概览。
- `requirement_execution_trace_matrix.csv`：权威追踪矩阵。
- `binding_candidate_debug_matrix.csv`：机器匹配候选，仅用于人工评审。
- `human_execution_report.md`：执行结果明细。
- `failed_cases.md`：失败聚合。
- `schemathesis/`：契约测试机器可读结果（运行契约测试后生成）。

## 5. 口径

- 设计态业务 Gherkin 是测试设计事实源。
- 只有 `confirmed` 的 API Binding 会编译并执行。
- UI-only 场景保留为 `e2e_pending`，不会转换为接口断言。
- Binding 中的显式 assertions 是执行断言事实源；case YAML 只保存请求与 OpenAPI 元数据。
"""
    output = quality_dir / "unified_quality_report.md"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(content, encoding="utf-8")
    record_generated([output], "unified_quality_report")
    print(f"unified report: {output}")


def _read_csv(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8") as file:
        return list(csv.DictReader(file))


def _scenario_status_count(rows: list[dict[str, str]], status: str, scopes: set[str] | None = None) -> int:
    return len(
        {
            row.get("scenario_id") or row.get("scenario_name")
            for row in rows
            if row.get("execution_status") == status and (scopes is None or row.get("automation_scope") in scopes)
        }
    )


def _operation_rows(operations) -> str:
    return "\n".join(
        f"| {op.operation_id} | {op.method} | {op.path} | {','.join(op.tags)} |"
        for op in operations
    )


def _trace_rows(rows: list[dict[str, str]]) -> str:
    grouped: dict[str, dict[str, str]] = {}
    for row in rows:
        key = row.get("scenario_id") or row.get("scenario_name", "")
        current = grouped.setdefault(
            key,
            {
                "requirement": row.get("requirement_id", ""),
                "scenario": f"{key} {row.get('scenario_name', '')}".strip(),
                "scope": row.get("automation_scope", ""),
                "binding": row.get("binding_status", ""),
                "operations": "",
                "assets": "",
                "execution": row.get("execution_status", ""),
            },
        )
        current["operations"] = _append_unique(current["operations"], row.get("operation_id", ""))
        asset = "/".join(value for value in (row.get("case_id", ""), row.get("dataset_id", "")) if value)
        current["assets"] = _append_unique(current["assets"], asset)
        if row.get("execution_status") == "failed":
            current["execution"] = "failed"
        elif row.get("execution_status") == "passed" and current["execution"] != "failed":
            current["execution"] = "passed"
    return "\n".join(
        "| {requirement} | {scenario} | {scope} | {binding} | {operations} | {assets} | {execution} |".format(
            **{key: _md(value) for key, value in row.items()}
        )
        for row in grouped.values()
    )


def _append_unique(current: str, value: str) -> str:
    values = [item for item in current.split(",") if item]
    if value and value not in values:
        values.append(value)
    return ",".join(values)


def _md(value: str) -> str:
    return str(value or "").replace("|", "\\|").replace("\n", " ")


if __name__ == "__main__":
    main()
