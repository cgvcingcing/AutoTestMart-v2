# bdd_framework

该目录承载 AI-BDD 主线的通用框架能力。它不负责生成业务规则，而是把设计态场景、安全外置配置、OpenAPI、人工确认 Binding 和 Behave 执行串成可审计链路。

## 模块分层

| 层 | 主要模块 | 职责 |
| --- | --- | --- |
| 外置工作区 | `workspace_config.py`、`artifact_config.py`、`generation_manifest.py` | 配置校验、环境变量展开、路径隔离、产物登记与安全清理 |
| 设计解析 | `scenario_parser.py`、`assertion_classifier.py` | 解析设计态 Gherkin，识别稳定场景 ID 和 automation scope |
| 接口索引 | `openapi_index.py`、`trace_matrix.py`、`openapi_naming.py` | 校验 OpenAPI、建立 operation 索引、生成可解释候选 |
| Binding | `scenario_binding.py`、`binding_quality.py` | 保存人工可审查映射、保留 confirmed 决策、生成权威追踪链 |
| 编译 | `feature_compiler.py`、`openapi_generator.py` | 由 confirmed Binding 生成 case/dataset 和执行态 Feature |
| 执行 | `case_loader.py`、`request_runner.py`、`extractor.py`、`assertion.py`、`schema_validator.py` | 参数渲染、HTTP、JSONPath、状态码/字段及受支持 OpenAPI schema 子集断言 |
| 报告 | `quality_report.py` | 汇总 Requirement → Scenario → Binding → Operation → Execution |

## 事实源边界

- 设计态业务 Gherkin：测试设计事实源，不包含 `case_id`、URL、JSONPath 或通用执行步骤。
- Scenario Binding：接口映射、顺序、提取、断言及人工确认状态的事实源。
- case/dataset：编译生成的请求与参数化数据；case 中的 OpenAPI response schema 是 schema 断言元数据。
- 执行态 Feature：可重建的 Behave 编译产物，只引用通用步骤。

## 运行原则

- 正式运行必须先通过 `configure_workspace()` 选择 `--config` 或 `AI_BDD_CONFIG`。
- 仓库内 fixture 仅由 `--project-fixtures` 显式启用。
- OpenAPI 校验失败立即中止，不吞掉校验异常。
- `candidate`、`blocked`、`unresolved` 在严格模式下阻断 API 编译。
- `e2e_pending` 被保留和统计，但不进入接口阶段 passed/failed。
- 只有 manifest 登记且 `cleanup: true` 的外置产物可以被例行清理。

响应 schema 校验当前支持本地 `$ref`、`allOf`、object 的 required/properties、array items 和基础类型；尚未覆盖完整 OpenAPI/JSON Schema 关键字。`jsonschema` 当前用于外置工作区配置校验。

依赖包括 Behave、Requests、PyYAML、Jinja2、jsonpath-ng、jsonschema、openapi-spec-validator、Schemathesis 4.21.10、openpyxl 和 allure-behave。以 `requirements-bdd.txt` 为准。
