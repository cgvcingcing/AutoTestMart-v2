"""Generate a unified AI-BDD quality dashboard."""

import csv
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from bdd_framework.artifact_config import output_quality_report_dir
from bdd_framework.openapi_index import build_operation_index


def main() -> None:
    quality_report_dir = output_quality_report_dir()
    operations = build_operation_index()
    trace_path = quality_report_dir / "scenario_api_trace_matrix.csv"
    trace_rows = _read_csv(trace_path)
    execution_path = quality_report_dir / "behave_execution_summary.yaml"

    content = f"""# AI-BDD 统一质量报告

## 1. 总览

| 指标 | 数量 |
| --- | --- |
| OpenAPI operation 总数 | {len(operations)} |
| 追踪矩阵行数 | {len(trace_rows)} |
| 已匹配 operation 数 | {len({row.get('operation_id') for row in trace_rows if row.get('operation_id')})} |
| 已执行 passed 行数 | {sum(1 for row in trace_rows if row.get('execution_status') == 'passed')} |

## 2. OpenAPI Operation 清单

| operationId | method | path | tags |
| --- | --- | --- | --- |
{_operation_rows(operations)}

## 3. 场景-接口追踪摘要

| scenario | operationId | confidence | execution |
| --- | --- | --- | --- |
{_trace_rows(trace_rows)}

## 4. 报告入口

- 项目级质量覆盖：`reports/quality_coverage/coverage_summary.md`
- Allure 报告：`reports/allure-report/index.html`

## 5. 当前剩余风险

- 真实 base_url、真实鉴权和真实测试数据需要业务方提供。
- AI 生成当前为模板化可插拔入口，未绑定真实大模型服务。
- OpenAPI 与 BDD 的语义匹配仍以规则为主，后续可接入模型增强。

## 6. 下一步建议

1. 用真实 OpenAPI 批量生成 feature/case/dataset。
2. 用 `-D env=real` 接入真实环境配置。
3. 对失败场景补充 blocked/failed 原因聚合。
4. 将 AI 模型接入 `bdd_framework/ai_pipeline.py`。
"""
    output = quality_report_dir / "unified_quality_report.md"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(content, encoding="utf-8")
    print(f"unified report: {output}")


def _read_csv(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8") as file:
        return list(csv.DictReader(file))


def _operation_rows(operations) -> str:
    return "\n".join(
        f"| {op.operation_id} | {op.method} | {op.path} | {','.join(op.tags)} |"
        for op in operations
    )


def _trace_rows(rows: list[dict[str, str]]) -> str:
    return "\n".join(
        f"| {row.get('scenario_name')} | {row.get('operation_id')} | {row.get('match_confidence')} | {row.get('execution_status')} |"
        for row in rows
    )


if __name__ == "__main__":
    main()
