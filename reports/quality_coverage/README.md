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

后续建议输出：

```text
reports/quality_coverage/coverage_summary.md
reports/quality_coverage/scenario_api_trace_matrix.csv
reports/quality_coverage/blocked_items.md
```

