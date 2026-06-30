"""Quality coverage report generation."""

import csv
from pathlib import Path
from typing import Any

from bdd_framework.case_loader import find_case
from bdd_framework.paths import QUALITY_REPORT_DIR
from bdd_framework.yaml_utils import load_yaml


def write_trace_matrix_csv(rows: list[dict[str, Any]], path: Path | None = None) -> Path:
    """Write trace matrix rows to CSV."""
    path = path or QUALITY_REPORT_DIR / "scenario_api_trace_matrix.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "requirement_id",
        "feature_file",
        "scenario_name",
        "scenario_tags",
        "operation_id",
        "method",
        "path",
        "openapi_file",
        "match_confidence",
        "match_reason",
        "execution_status",
        "case_id",
        "dataset_id",
    ]
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames)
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
    for row in rows:
        matched = [
            item
            for item in executions
            if _same_scenario(row["scenario_name"], item.get("scenario", ""))
            and _same_operation(row.get("operation_id", ""), item.get("case_id", ""))
        ]
        if matched:
            row["execution_status"] = "passed"
            row["case_id"] = ",".join(sorted({item.get("case_id") or "" for item in matched if item.get("case_id")}))
            row["dataset_id"] = ",".join(
                sorted({item.get("dataset_id") or "" for item in matched if item.get("dataset_id")})
            )
    return rows


def _same_scenario(matrix_name: str, execution_name: str) -> bool:
    """Return whether a matrix scenario and a behave execution scenario match."""
    if matrix_name == execution_name:
        return True
    return execution_name.startswith(f"{matrix_name} -- @")


def _same_operation(operation_id: str, case_id: str) -> bool:
    """Return whether an execution case maps to the matrix operation."""
    if not operation_id or not case_id:
        return False
    try:
        case, _ = find_case(case_id)
    except KeyError:
        return False
    return case.get("openapi", {}).get("operation_id") == operation_id


def write_coverage_summary(rows: list[dict[str, Any]], path: Path | None = None) -> Path:
    """Write a lightweight Markdown coverage summary."""
    path = path or QUALITY_REPORT_DIR / "coverage_summary.md"
    path.parent.mkdir(parents=True, exist_ok=True)

    scenario_count = len({row["scenario_name"] for row in rows})
    operation_count = len({row["operation_id"] for row in rows})
    high_count = sum(1 for row in rows if row["match_confidence"] == "high")
    medium_count = sum(1 for row in rows if row["match_confidence"] == "medium")
    low_count = sum(1 for row in rows if row["match_confidence"] == "low")
    passed_count = sum(1 for row in rows if row.get("execution_status") == "passed")

    content = f"""# AI-BDD 质量覆盖报告

## 1. 覆盖概览

| 指标 | 数量 |
| --- | --- |
| BDD 场景数 | {scenario_count} |
| 匹配 OpenAPI operation 数 | {operation_count} |
| 高置信匹配 | {high_count} |
| 中置信匹配 | {medium_count} |
| 低置信匹配 | {low_count} |
| 已关联 passed 执行记录 | {passed_count} |

## 2. 说明

- 本报告由 `scripts/generate_quality_report.py` 生成。
- 当前版本用于验证 BDD 场景与 OpenAPI operation 的追踪关系。
- 已合并 behave passed 执行记录；failed、blocked、skipped 的原因聚合可继续增强。

## 3. 追踪矩阵

详见 `scenario_api_trace_matrix.csv`。
"""
    path.write_text(content, encoding="utf-8")
    return path
