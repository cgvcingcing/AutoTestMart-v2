# bdd_framework

本包是 AutoTestMart-v2 的可安装运行时，不依赖仓库根目录中的业务资产或支持文件。

| 能力 | 模块 | 主要成熟框架 |
| --- | --- | --- |
| 配置与路径边界 | `config_models.py`、`workspace_config.py`、`artifact_config.py` | Pydantic v2 |
| 领域契约 | `domain.py`、`case_loader.py` | Pydantic v2 |
| Gherkin 解析与分类 | `scenario_parser.py`、`assertion_classifier.py` | gherkin-official |
| OpenAPI 索引与生成 | `openapi_index.py`、`openapi_generator.py` | openapi-spec-validator |
| Binding | `scenario_binding.py`、`binding_quality.py` | RapidFuzz + 薄领域门禁 |
| 编译 | `feature_compiler.py` | 薄领域编译层 |
| HTTP 执行 | `request_runner.py`、`template.py` | requests、urllib3、Jinja2 |
| OpenAPI 运行时校验 | `openapi_runtime.py` | openapi-core |
| 数据库查询、断言与受控变更 | `database/` | SQLAlchemy、PyMySQL、SQLGlot、Tenacity |
| Behave 支持 | `behave_support/` | Behave、Allure Behave、importlib.resources |
| 契约测试 | `contract_runner.py` | Schemathesis |
| AI 草稿 | `ai_pipeline.py`、`design_artifacts.py` | Template provider、可选 LiteLLM |
| 脱敏与报告 | `redaction.py`、`quality_report.py` | 薄领域适配层 |
| CLI | `cli.py`、`__main__.py` | Click |

## 三层边界

- 逻辑层：Requirement、Scenario、Scope、断言意图和人工评审结论。
- 物理资产层：外置 OpenAPI、Binding、Case、Dataset、可执行 Feature。
- 执行层：请求、OpenAPI 校验、Execution、Allure 和质量报告。

`domain.py` 中的 v2 模型是跨层契约事实源。执行和报告使用完整 operation identity：`source_id + operation_id + method + path`。

## 打包约束

- `bdd_framework.behave_support` 随 wheel 打包，并通过 `importlib.resources` 安装到外置可执行 Feature 目录。
- CLI 不从仓库根目录导入运行时实现；正式编排位于应用服务，Click 层只负责参数、输出和退出码。
- 仓库不保留 `scripts/` 或根 `features/` 兼容层。
- 配置 JSON Schema 必须通过 `export_config_schema(explicit_path)` 从 Pydantic 模型机械生成。
