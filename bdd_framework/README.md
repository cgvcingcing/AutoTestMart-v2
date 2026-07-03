# bdd_framework

该目录用于承载 AI-BDD 改造中的通用胶水层。

目标不是大量自研接口测试框架，而是把成熟库组合起来：

- behave：BDD 执行
- requests/httpx：HTTP 请求
- PyYAML：接口用例和数据集读取
- Jinja2：参数渲染
- jsonpath-ng：响应字段提取
- jsonschema：响应结构校验
- openapi-spec-validator / prance / openapi-core：OpenAPI 解析和校验
- Schemathesis：OpenAPI 契约、边界、异常测试
- allure-behave：测试报告

当前模块：

| 模块 | 作用 |
| --- | --- |
| `paths.py` | 项目路径约定 |
| `yaml_utils.py` | YAML 读写 |
| `case_loader.py` | 读取接口用例和数据集 |
| `template.py` | 使用 Jinja2 渲染变量 |
| `request_runner.py` | 执行真实 HTTP 请求 |
| `extractor.py` | 使用 JSONPath 提取响应字段 |
| `assertion.py` | 执行状态码和字段断言 |
| `openapi_index.py` | 读取 OpenAPI、校验并建立 operation 索引 |
| `scenario_parser.py` | 解析 feature 场景摘要 |
| `trace_matrix.py` | 生成场景-接口追踪矩阵 |
| `data_generator.py` | 基于 OpenAPI schema 生成多维数据集 |
| `quality_report.py` | 汇总质量覆盖报告、执行结果报告和失败聚合 |

一键运行：

```bash
venv/bin/python scripts/run_ai_bdd_pipeline.py
```

当前闭环已支持：

- behave 中文 Gherkin
- 通用步骤库
- 接口用例 YAML
- 固定数据集和 OpenAPI 生成数据集
- 真实 HTTP 请求执行
- JSONPath 字段提取
- 状态码和字段断言
- OpenAPI operation 索引
- BDD 场景与 OpenAPI 接口追踪矩阵
- Allure 报告
- 质量覆盖报告、人类可读执行报告和失败聚合报告
