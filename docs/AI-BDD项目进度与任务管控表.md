# AutoTestMart-v2 项目进度与任务管控表

状态基线：2026-08-12。

## 已完成

| 项目 | 状态 | 验收口径 |
| --- | --- | --- |
| 外置工作区 v2 | 完成 | `root/project_name/requirement_name` 标识一个需求；固定派生四个目录；配置和正式资产禁止位于仓库内 |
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
| CLI | 完成 | `ai pipeline` 是唯一正式执行入口；底层生成、Binding、编译、报告与清理命令供 AI 编排层确定性调用；无普通 run/pipeline/contract |
| AI 编排闭环 | 完成 | `preflight/init/refresh/prepare/approve/approve-execution/pipeline/failure-note/status`；G0-G9；单评审人和一次性执行确认 |
| 需求材料规范化 | 完成 | 支持文档、PDF、Word、原型图和截图；合并生成 `normalized/YYYYMMDD-NN.md`；原材料哈希变化自动失效 |
| 环境门禁 | 完成 | `test/release`；release 禁止正式执行；环境变化使 G4/G5/G6/G9 和执行确认失效 |
| Workspace 编排锁 | 完成 | 同一 workspace 同时只允许一个写入任务；锁可重入、可报告占用者并恢复失效进程锁 |
| 数据库闭环 | 完成 | 直接实例凭据、命名 SELECT/INSERT/UPDATE/DELETE、库表 permission、事务回滚和脱敏证据 |
| wheel 运行边界 | 完成 | Behave 支持、编排服务和报告能力位于正式包内 |
| 依赖治理 | 完成 | PEP 621、pip-tools lock、venv 外置 |
| 单一架构清理 | 完成 | 仓库不保存业务资产、平行入口、重复模块或历史兼容配置；wheel 只包含当前包结构 |
| 框架测试 | 完成 | pytest 使用 tmp_path 动态生成临时外置工作区 |

## 持续治理项

| 项目 | 优先级 | 触发条件 | 完成定义 |
| --- | --- | --- | --- |
| 真实业务基准链路复验 | P0 | 2026-07-15 首次真实链路已执行但 G9 blocked | 修复后的 Requirement→Execution 可重复运行，业务、契约、环境和框架问题分层，报告统计一致 |
| AI 多轮交互式全链路编排持续验证 | P0 | 已完成首轮真实需求和接口文档验证 | 持续复验完整闭环；全过程保留人工门禁、run identity、证据、差异和迭代记录 |
| AI Skill 跨宿主适配 | 完成 | 已同时支持 Codex（AGENTS.md + agents/openai.yaml）和 Claude Code（CLAUDE.md + agents/claude.yaml）；Skill 内容单一事实源，两套宿主共用同一 SKILL.md |
| 密钥系统集成 | P1 | 环境不再允许普通环境变量 | provider/adapter 不把密钥写入配置或日志 |
| 独立 E2E 层 | P1 | 需要消费 e2e_pending | API 与 E2E 独立 Binding、执行和结果口径 |
| Binding Schema 发布 | P2 | 外部编辑器需要提示 | 从 Pydantic 模型导出并纳入兼容策略 |
| OpenAPI 3.1 特性支持 | P2 | 真实规范使用 3.1 特性 | validator/runtime/generator 兼容性测试通过 |

## 变更控制

- 新能力优先选择社区成熟框架；没有对应成熟框架时只增加薄领域适配层。
- 任何新持久化字段必须进入 Pydantic 模型、版本契约、测试和文档。
- Workspace 和 Binding 当前只接受 2.0；Workspace 必填 `root/project_name/requirement_name`，不接受版本迁移或其他字段推断。
- 当前范围明确不增加敏捷接口测试、多 workspace 调度、并发压测、多用户 token 和网页后台；这些内容不得以待办形式混入现行路线图。
- 任何新正式输入或输出必须复用 `workspace.root` 派生目录并定义清理边界。
- 不得重新引入仓库级平行编排入口或业务运行资产。
- 进度只以可执行测试、构建和外置工作区证据判定，不以文件数量判定。
