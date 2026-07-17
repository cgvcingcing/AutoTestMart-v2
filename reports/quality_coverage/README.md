# quality_coverage

该目录用于输出 AI-BDD 改造后的质量覆盖报告。

覆盖报告应回答：

- 哪些需求已覆盖？
- 哪些 BDD 场景已执行？
- 哪些 OpenAPI operation 已覆盖？
- 哪些接口未覆盖？
- 正向、逆向、边界、异常、等价类、错误推测法分别覆盖了多少？
- 哪些失败？
- 哪些阻塞？
- 阻塞原因是什么？

当前输出：

```text
reports/quality_coverage/coverage_summary.md
reports/quality_coverage/scenario_api_trace_matrix.csv
reports/quality_coverage/matcher_debug_matrix.csv
reports/quality_coverage/human_execution_report.md
reports/quality_coverage/failed_cases.md
reports/quality_coverage/unified_quality_report.md
```

说明：

- `scenario_api_trace_matrix.csv` 是主追踪矩阵，只保留每个场景的主匹配。
- `matcher_debug_matrix.csv` 是匹配候选调试矩阵，用于审查 medium/low 候选。
- `human_execution_report.md` 是人类可读执行报告。
- `failed_cases.md` 聚合最终失败场景及失败根因。
