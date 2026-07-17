# AutoTestMart-v2 项目进度与任务管控表

状态基线：2026-07-16。

## 已完成

| 项目 | 状态 | 验收口径 |
| --- | --- | --- |
| 外置工作区 v2 | 完成 | 支持单一 `workspace.root` 自动派生四 root，并兼容旧四 root 配置；配置和正式资产禁止位于仓库内 |
| Pydantic 领域契约 | 完成 | Binding、Case、Dataset、Execution 使用 v2 strict models |
| OpenAPI 索引 | 完成 | openapi-spec-validator、稳定 source_id、完整 operation identity |
| OpenAPI 资产生成 | 完成 | `$ref`、保守 `allOf`、media type、unresolved_fields |
| Gherkin 解析 | 完成 | gherkin-official AST 覆盖 Rule/Background/Outline/DocString/DataTable |
| Binding 候选与门禁 | 完成 | RapidFuzz 候选、人工 confirmed、fingerprint 失效 |
| 编译 | 完成 | operation/case/dataset identity 与归属校验 |
| HTTP 执行 | 完成 | requests Session、Retry、pool、timeout、TLS、proxy |
| OpenAPI 运行时校验 | 完成 | openapi-core 校验 prepared request/response |
| 执行证据 | 完成 | operation 级 execution_id、run_id 隔离、请求前失败留证、camelCase/suffix token 与响应头/体递归脱敏、响应体保留策略 |
| 报告 | 完成 | Scenario ID/Instance/Operation 三层口径、实例最终状态互斥、严格追踪键、原子写入 |
| CLI | 完成 | Click 统一暴露 scaffold/generate/binding/compile/run/report/contract/clean/pipeline，且为唯一正式入口；工作流逻辑位于应用服务 |
| Codex AI 编排闭环 | 完成 | Codex 自动发现编排与测试设计 Skill；外置状态持久化；G0-G9 门禁；`ai init/prepare/approve/pipeline/failure-note/status` 闭环 |
| 数据库闭环 | 完成 | 读写 Engine 分离、命名 SELECT/INSERT/UPDATE/DELETE、白名单、环境保护、事务回滚和脱敏证据 |
| wheel 运行边界 | 完成 | Behave 支持和 Schemathesis 编排位于正式包内 |
| 依赖治理 | 完成 | PEP 621、pip-tools lock、venv 外置 |
| 仓库业务资产清理 | 完成 | 仓库不保存需求图、业务 Feature、OpenAPI 样例或固定业务数据 |
| 框架测试 | 完成 | pytest 使用 tmp_path 动态生成临时外置工作区 |

## 持续治理项

| 项目 | 优先级 | 触发条件 | 完成定义 |
| --- | --- | --- | --- |
| 真实业务基准链路复验 | P0 | 2026-07-15 首次真实链路已执行但 G9 blocked | 修复后的 Requirement→Execution 可重复运行，业务、契约、环境和框架问题分层，报告统计一致 |
| AI 多轮交互式全链路编排持续验证 | P0 | 已完成首轮真实需求和接口文档验证 | 持续复验完整闭环；全过程保留人工门禁、run identity、证据、差异和迭代记录 |
| AI Skill 跨宿主适配 | P1 | 需要在 Codex 之外复用同一闭环 | 保持仓库 Skill 单一事实源，为目标宿主增加发现/安装 adapter；不复制漂移的 Skill 内容 |
| 密钥系统集成 | P1 | 环境不再允许普通环境变量 | provider/adapter 不把密钥写入配置或日志 |
| 独立 E2E 层 | P1 | 需要消费 e2e_pending | API 与 E2E 独立 Binding、执行和结果口径 |
| 共享状态并发锁 | P1 | 引入并行编排写操作 | 当前报告按 run 隔离且文件原子替换；进一步保证 state/manifest 读改写无丢失更新 |
| Binding Schema 发布 | P2 | 外部编辑器需要提示 | 从 Pydantic 模型导出并纳入兼容策略 |
| OpenAPI 3.1 深度能力 | P2 | 真实规范使用 3.1 特性 | validator/runtime/generator 兼容性测试通过 |

## 变更控制

- 新能力优先选择社区成熟框架；没有对应成熟框架时只增加薄领域适配层。
- 任何新持久化字段必须进入 Pydantic 模型、版本契约、测试和文档。
- Workspace 和 Binding 当前只接受 2.0；Workspace 2.0 允许 `workspace.root` 或完整四 root 两种互斥写法，不接受版本迁移或其他字段推断。
- 任何新正式输入或输出必须先定义外置 root 和清理边界。
- 不得重新引入 `scripts/` 或根 `features/` 并行编排入口。
- 进度只以可执行测试、构建和外置工作区证据判定，不以文件数量判定。
