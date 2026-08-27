# bdd_framework

本包是 AutoTestMart-v2 的可安装运行时，不依赖仓库根目录中的业务资产或支持文件。

| 能力 | 模块 | 主要成熟框架 |
| --- | --- | --- |
| 配置与路径边界 | `config/models.py`、`config/workspace.py` | Pydantic v2 |
| 领域契约 | `domain/` | Pydantic v2 |
| Gherkin 解析、分类与匹配 | `bdd/parser.py`、`bdd/classifier.py`、`bdd/matcher.py` | gherkin-official、RapidFuzz |
| OpenAPI 索引与生成 | `openapi/index.py`、`openapi/generator.py` | openapi-spec-validator |
| Binding | `binding/` | 严格 2.0 校验与人工评审门禁 |
| 编译 | `bdd/compiler.py` | 只编译 confirmed Binding |
| HTTP 执行 | `runtime/http.py`、`runtime/templates.py` | requests、urllib3、Jinja2 |
| OpenAPI 运行时校验 | `openapi/runtime.py` | openapi-core |
| 数据库查询、断言与受控变更 | `database/` | SQLAlchemy、PyMySQL、SQLGlot、Tenacity |
| 受控造数 | `generation/` | Misata（可选 `generator` extra）负责生成，本包只负责目录、映射和运行记录 |
| Behave 支持 | `behave_support/` | Behave、可选 Allure、importlib.resources |
| AI 草稿 | `ai/` | Template provider、可选 LiteLLM |
| 脱敏与报告 | `config/redaction.py`、`reporting/` | 薄领域适配层 |
| 应用编排 | `application/` | 显式 WorkspaceConfig 注入 |
| CLI | `cli.py`、`__main__.py` | Click |

## 三层边界

- 逻辑层：Requirement、Scenario、Scope、断言意图和人工评审结论。
- 物理资产层：外置 OpenAPI、Binding、Case、Dataset、可执行 Feature。
- 执行层：请求、OpenAPI 校验、Execution、Allure 和质量报告。

`domain/` 中的 v2 模型是各层共同遵守的契约定义。执行和报告使用完整 operation identity：`source_id + operation_id + method + path`。

- Workspace 和 Binding 均只接受 2.0，不提供旧版本迁移或隐式推断。
- OpenAPI 生成器只生成 Case/Dataset；可执行 Feature 只能由人工确认的 Binding 编译生成。
- `binding approve` 对 operations、effect、assertions、数据库动作和 examples 生成 reviewed_fingerprint；确认后任何语义修改都会阻断加载。
- Jinja 表达式使用 NativeEnvironment 保留原生类型；正式 Behave 子进程只使用当前已安装包，不注入仓库 PYTHONPATH。

## 打包约束

- `bdd_framework.behave_support` 随 wheel 打包，并通过 `importlib.resources` 安装到外置可执行 Feature 目录。
- CLI 不从仓库根目录导入运行时实现；正式编排位于应用服务，Click 层只负责参数、输出和退出码。
- 仓库不保留平行运行入口或仓库级 Behave 资产层。
- Workspace 配置只接受 `workspace.root`，所有输入与产物目录由该根固定派生。
- Workspace 同时要求 `project_name`、`requirement_name`；环境要求 `name/kind/base_url`，`kind` 只接受 `test/release`。
- `ai pipeline` 是唯一正式执行入口；底层 `run_behave()` 和 `run_pipeline()` 是内部应用服务，不是公共 CLI。
- 所有写入型 CLI 使用同一 workspace 编排锁；同一时间只允许一个任务，同线程内部调用可重入。
- 配置 JSON Schema 必须通过 `export_config_schema(explicit_path)` 从 Pydantic 模型机械生成。
