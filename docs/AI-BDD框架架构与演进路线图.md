# AI-BDD 框架架构与演进路线图

> 2026-11-17 冻结：v2 依赖标准 OpenAPI，与实际工作（接口主要靠 Charles 抓包，没有文档传承）不符。v2 代码、文档和测试保留，不再扩展，也不作为默认路线推荐；新版执行能力在 qa-agent 中以抓包为输入实现，用户只做两次确认（批注问题、确认执行计划），详见产品约定。下面的“下一阶段”不再排期。
>
> 2026-09-30 方向调整：新版按 [轻型 QA Agent 产品约定与实施计划](轻型QA-Agent产品约定与实施计划.md) 推进。本文保留现有 v2 架构的说明，下面的“下一阶段”及“不支持仅有接口资料”等旧演进边界不再约束新版设计。现有运行时的门禁与安全限制在新版替代实现完成前仍然生效；不能依据设计计划直接绕过现有执行检查。

## 1. 当前结论

AutoTestMart-v2 只保留一套架构：可安装、资产外置、契约严格、CLI 统一。本文件记录现行设计和后续演进边界，不再记录已淘汰实现的迁移说明。

当前主链路：

```text
外置需求/PRD → 待评审设计 scaffold → 人工评审设计态 Gherkin ─┐
外置 OpenAPI → operation index ──────────────────────────┴→ 候选 Binding
                                                        → 人工 confirmed Binding ─┐
外置 OpenAPI → Case/Dataset ─────────────────────────────────────────────────────┴→ 编译 Feature
  → compile + dry-run → 一次性人工执行确认 → HTTP + OpenAPI runtime validation
  → operation-level Execution
  → strict quality report
```

## 2. 已落地架构决策

### 2.1 逻辑层

- Requirement、Rule、Scenario、Scope 和断言意图与 HTTP 技术细节分离。
- Scenario ID 是设计、Binding、执行和报告的稳定主键。
- API、API-indirect、E2E-pending、Unresolved 的可观测边界互斥。
- AI/匹配结果只产生 candidate，不替代人工业务确认。

### 2.2 物理资产层

- OpenAPI、Binding、Case、Dataset、可执行 Feature 全部位于外置 workspace。
- Workspace 和 Binding 只接受 2.0；当前运行时不提供旧版本迁移、兼容读取或字段推断。
- OpenAPI 生成阶段只产出 Case/Dataset；可执行 Feature 只能由人工 confirmed Binding 编译。
- OpenAPI operation 使用 `source_id + operation_id + method + path` 唯一标识。
- Case 不复制响应 Schema；Dataset 显式记录所属 Case、operation identity、values 和 unresolved_fields。
- manifest 只清理可证明安全的外置生成资产。

### 2.3 执行层

- Behave 消费编译 Feature 和包内通用步骤。
- HTTP 传输直接复用成熟的 requests.Session。
- openapi-core 从外置原始规范做 operation 级请求/响应校验。
- 每个 operation 生成独立 Execution；报告按完整严格键关联。
- Allure、Execution、性能记录和质量报告均按 run 外置。
- 当前支持 Codex 与 Claude Code 作为交互端；门禁状态、资产契约、编译、执行和报告不依赖特定 AI 私有格式。
- `ai pipeline` 是唯一正式执行入口；CLI 不公开普通 `run/pipeline/contract`。

## 3. 社区框架采用策略

| 问题 | 采用方案 | 领域薄层职责 |
| --- | --- | --- |
| 配置/模型 | Pydantic v2 | root 隔离和业务错误文案 |
| OpenAPI 文档校验 | openapi-spec-validator | 多 source identity 索引 |
| OpenAPI 运行时 | openapi-core | Case/Execution 适配 |
| Gherkin AST | gherkin-official | Scope 与 Scenario ID 门禁 |
| HTTP | requests + urllib3 Retry | 外置 transport 映射与证据 |
| 匹配 | RapidFuzz | 可解释权重和人工门禁 |
| CLI | Click | 命令入口、参数解析、用户输出和退出码 |
| AI provider | LiteLLM（可选） | 不伪造事实的草稿协议 |
| 数据库 | SQLAlchemy + SQLGlot + Tenacity | 命名 SQL、实例/库/表授权、安全门禁、事务与脱敏证据 |

报告关联、Binding 审核、资产 ownership 等属于项目领域规则，没有合适的通用框架替代，因此保留薄实现并通过回归测试约束。

## 4. 明确不做

- 不把 OpenAPI 当作业务需求或业务断言事实源。
- 不把 Template provider 的脚手架宣称为 AI 理解结果。
- 不自动把 candidate 升级为 confirmed。
- 不把 UI 结果转换成 API 成功。
- 不把未经声明与授权的 `minimum`、类型默认值或随机值伪装为业务测试数据；受控造数产物必须携带 generated_data 证据（spec 与种子可追溯）并经 G4 人工确认。
- 不在仓库内保存正式输入、生成资产、运行数据、报告、venv 或固定业务 fixture。
- 不提供任意 SQL 控制台；数据库能力仅允许外置命名 SELECT/INSERT/UPDATE/DELETE，并受实例/库/表 permission、G6 和行数上限约束。
- 不支持仅凭 OpenAPI 和口头范围启动的敏捷接口测试；正式闭环至少需要一种需求材料。
- 不执行 `environment.kind=release`，不提供生产强制绕过。
- 不增加多 workspace 调度、并发压测、多用户 token 或网页后台。

## 5. 真实基准链现状与下一阶段

### 5.1 P0：真实业务基准链复验

2026-07-15 已完成首个外置真实业务项目执行，G9 因真实业务差异、审批/时间契约缺口、环境数据隔离和框架证据问题保持 blocked。下一步目标是在完成框架修复后复验完整追踪链。

验收：

- 每个 API 场景都有 confirmed Binding 或明确 blocked 原因。
- 多 operation 参数传递可执行。
- OpenAPI runtime、业务断言和运行环境问题口径分离。
- Execution、Allure 和质量矩阵一致。
- 清理后可从外置输入重建所有生成资产。

### 5.2 P1：密钥与环境治理

- 接入企业 secret provider 时采用成熟 SDK。
- 把环境探活、权限和依赖检查合并为独立的 preflight。
- 证书、token 和代理值不得进入报告、manifest 或异常文本。

### 5.3 P1：独立 E2E 层

- 为 e2e_pending 定义独立 Binding 和执行器。
- 浏览器采用成熟框架，不复用 API 通过状态。
- 报告层共享 Requirement/Scenario 追踪，但结果分别判定。

### 5.4 P2：契约演进

- 发布 Binding JSON Schema。
- 若未来发布后续主版本，迁移必须由独立显式工具完成，不得在当前运行时静默兼容。
- 增加 OpenAPI 3.1 真实规范兼容矩阵。
- 对外置资产做变更影响报告。

## 6. 完成定义

每个阶段必须同时满足：

- 代码实现、Pydantic 契约、JSON Schema、文档一致。
- 正式输入输出全部外置。
- 测试只使用临时外置工作区。
- wheel 安装后不依赖仓库根目录。
- CLI 返回正确退出码，敏感信息不落盘。
- 不存在按名称、标题或不完整 operation 字段的模糊追踪。
