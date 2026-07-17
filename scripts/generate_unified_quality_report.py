"""Generate a unified AI-BDD quality dashboard."""

import csv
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
| 最终通过场景数 | {sum(1 for row in trace_rows if row.get('execution_status') == 'passed')} |
| 最终失败场景数 | {sum(1 for row in trace_rows if row.get('execution_status') == 'failed')} |
| 未执行场景数 | {sum(1 for row in trace_rows if row.get('execution_status') == 'not_run')} |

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
- 人类可读执行报告：`reports/quality_coverage/human_execution_report.md`
- 失败用例聚合：`reports/quality_coverage/failed_cases.md`
- 主追踪矩阵：`reports/quality_coverage/scenario_api_trace_matrix.csv`
- 匹配调试矩阵：`reports/quality_coverage/matcher_debug_matrix.csv`
- Allure 报告：`reports/allure-report/index.html`

## 5. 当前剩余风险

- 真实 base_url、真实鉴权和真实测试数据需要业务方提供。
- AI 生成当前为模板化可插拔入口，未绑定真实大模型服务。
- OpenAPI 与 BDD 的语义匹配仍以规则为主；`matcher_debug_matrix.csv` 用于审查候选匹配。

## 6. 下一步建议

1. 通过 `test_data/env/real.yaml` 配置真实环境、外置 OpenAPI、外置数据源和输出目录。
2. 用真实 OpenAPI 批量生成 feature/case/dataset，并审查 Examples 与 dataset 语义字段。
3. 结合 `failed_cases.md` 定位失败根因，修正 OpenAPI schema、测试数据或接口行为。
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
