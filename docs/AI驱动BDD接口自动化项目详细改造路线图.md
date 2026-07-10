# AI 驱动 BDD 接口自动化项目详细改造路线图

## 1. 目标

项目目标不是让 AI 直接拼接可执行接口脚本，而是建立可审查、可重建、可追踪的测试生产链：

```text
外置输入 + 外置配置
  → 范式 PRD
  → 测试用例 Skill 生成设计态业务 Gherkin
  → Scope 分类
  → OpenAPI 接口集候选
  → 人工确认 Scenario Binding
  → case/dataset/JSONPath 执行协议
  → 编译执行态 Feature
  → HTTP 参数化执行
  → Allure + 质量覆盖报告
```

## 2. 三层资产模型

### 2.1 设计态业务 Gherkin

职责：表达“为什么测、测什么、业务结果是什么”。

- 输入：范式 PRD、澄清结论、业务规则。
- 生成方：测试用例 Skill/AI，人工评审。
- 稳定键：`@SCN-*`。
- 可观测范围：api、api_indirect、e2e_pending、unresolved。
- 禁止：case_id、dataset_id、URL、operationId、JSONPath、通用执行步骤。

它是唯一测试设计事实源。

### 2.2 Scenario Binding

职责：把设计意图与当前技术实现连接起来。

- 保存 OpenAPI operation 候选及匹配理由。
- 保存人工确认状态和评审证据。
- 支持一个场景绑定多个 operation。
- 保存 case/dataset、执行顺序、提取和显式断言。
- 允许在 OpenAPI 或生成资产更新后保留 confirmed 决策。

它是接口执行映射事实源。

### 2.3 执行态 Feature

职责：让 Behave 使用稳定通用步骤执行 confirmed Binding。

- 由编译器生成。
- 可删除、可重建。
- 不手工维护。
- 不反向成为业务测试设计事实源。

## 3. 为什么必须分层

直接让 AI 从 PRD 生成带 case_id 的 Feature 会产生四类问题：

1. 业务意图被当前接口结构绑死，接口变化会污染测试设计。
2. AI 匹配错误会被误认为已确认自动化。
3. UI 结果可能被错误替换成接口字段断言。
4. 人工难以区分“业务覆盖”和“技术执行覆盖”。

分层后，业务场景可以稳定存在，Binding 可随实现变化而重新评审，执行 Feature 可随时重建。

## 4. 外置工作区架构

正式输入和配置全部放在仓库外：

```text
external-workspace/
├── ai-bdd.yaml
├── inputs/       # 人工或外部系统提供的事实资产
├── generated/    # 可生成资产与人工管理 Binding
├── runtime/      # Allure results、运行态中间结果
└── reports/      # 质量报告、Allure HTML、契约报告
```

框架通过 JSON Schema 校验配置，并在任何输入读取或产物写入前做 root 越界保护。四个 root 必须彼此独立，正式配置文件也必须位于仓库外。正式运行禁止项目内 fallback，只有 `--project-fixtures` 可显式启用仓库测试资产。

脱敏示例配置进入版本控制是为了稳定字段契约和帮助使用者创建外置配置；它不包含真实路径、账号、token 或业务数据，因此不与“正式配置外置”矛盾。

## 5. 已落地阶段

### 阶段 A：外置配置和安全产物管理

已实现：

- `workspace_config.py`：选择、校验、展开外置配置。
- `artifact_config.py`：所有输入输出目录从配置解析。
- `generation_manifest.py`：登记生成产物和清理属性。
- `clean_ai_bdd_artifacts.py`：只清理 manifest 允许项。
- `config/schema/ai-bdd-workspace.schema.json`。
- `config/examples/ai-bdd-workspace.example.yaml`。

关键结果：输入资产和生成产物彻底分目录；人工 confirmed Binding 不会被例行清理。

### 阶段 B：设计态 Gherkin 与 Scope

已实现：

- Feature 标签继承。
- Scenario/Scenario Outline/Examples 解析。
- `@SCN-*`、`@SCENARIO-*`、`@SID-*` 等稳定 ID 兼容。
- API、API-indirect、E2E-pending、unresolved 分类。
- 缺场景 ID、显式 unresolved 或 API/UI 混合场景阻断。

关键结果：当前接口自动化阶段不定义 UI 断言转换。UI-only 设计保留，等待未来独立 E2E 层。

### 阶段 C：OpenAPI 与 Scenario Binding

已实现：

- OpenAPI 校验和 operation 索引。
- 规则化、可解释的候选匹配。
- candidate/confirmed/blocked/not_applicable 状态。
- confirmed operations、examples、review 和 unresolved 保留。
- 多接口 sequence、extracts、assertions。

关键结果：机器候选永远不会自动成为权威执行映射。

### 阶段 D：编译式接口执行

已实现：

- OpenAPI 生成 case/dataset。
- 业务流水线不再为每个 operation 直接生成正式执行 Feature。
- confirmed Binding 编译为 Behave 通用步骤 Feature。
- 参数化 Examples、运行期提取、状态码、JSONPath 等值和 schema 断言。
- dry-run 后执行真实 HTTP。

关键结果：设计态与执行态彻底分层，执行产物可重建。

### 阶段 E：契约与质量报告

已实现：

- Schemathesis 4.21.10，使用 `--url`。
- NDJSON 与 summary 输出，保留非零退出码。
- 权威追踪矩阵和候选调试矩阵分离。
- e2e_pending 独立统计。
- Allure request/response 证据。

权威追踪链：

```text
Requirement
→ Design Scenario
→ automation_scope
→ binding_status
→ confirmed Operations
→ case/dataset
→ Execution
```

### 阶段 F：上游资产和 Skill 对齐

已实现：

- 外置 raw requirement 文本/Markdown 输入。
- clarification、范式 PRD、设计态 Gherkin scaffold 输出。
- 上游设计资产登记为 `cleanup: false`，不会在执行前被默认清理。
- 测试用例 Skill 强制稳定场景 ID、单一 Scope 和业务表达。
- Skill 禁止输出执行 Binding 细节。

## 6. 关键实现约束

### 6.1 OpenAPI 不是业务测试设计

OpenAPI 可提供接口形状、参数和 schema，但不能替代 PRD 中的业务规则。OpenAPI 生成的 case/dataset 是执行素材；业务场景仍由范式 PRD 和测试设计方法产生。

### 6.2 case YAML 不是断言事实源

case 保存 method、path、headers、parameters/body 和 OpenAPI 元数据。业务执行断言由 confirmed Binding 显式声明。schema 断言读取 `case.openapi.response_schema`。

### 6.3 UI 结果不能由 API 成功代替

例如“页面展示角标”和“接口返回活动标识”是两个可关联但不同的可观测行为。当前阶段前者是 e2e_pending，后者可为 api；必须拆成独立场景，分别追踪。

### 6.4 清理必须可证明安全

清理脚本不能按目录猜测生成文件。只有 manifest 登记、位于允许 root、且 cleanup=true 的条目可删除。人工管理的 Binding cleanup=false，清理后其 manifest 登记也必须保留。

### 6.5 外置优先不是“可选优先级”

正式运行没有仓库业务 fallback。若缺外置配置或输入，应 fail-fast。仓库 fixture 只服务框架测试。

## 7. 后续改造路线

### 7.1 真实业务基准试点

目标：用一条真实业务链验证架构，而不是继续增加模拟能力。

验收：

- 外置范式 PRD、设计态 Gherkin 和 OpenAPI 完整。
- API 场景均有人工确认 Binding 或明确阻塞原因。
- 多接口参数传递可执行。
- Allure 与权威追踪矩阵一致。
- 真实配置和业务资产不进入仓库。

### 7.2 Binding Schema 与变更影响分析

目标：让 Binding 更容易编辑、校验和升级。

计划：

- 为 Binding 增加 JSON Schema。
- 校验 operationId 在当前 OpenAPI 中存在。
- 检测 case/dataset 是否存在。
- 设计场景或 OpenAPI 变化时生成影响报告。
- 对 confirmed 变更要求重新评审。

### 7.3 数据与环境生命周期

目标：解决真实接口测试的数据准备、隔离和回收。

计划：

- 外置数据源契约标准化。
- 当前继续使用 YAML/JSON/CSV/Excel 和 SQL 导出 JSON，不宣称直接数据库连接能力。
- fixture setup/teardown 与证据记录。
- 运行实例隔离和并发安全。
- 环境探活、权限和依赖检查。
- 密钥系统集成，避免长效 token。

### 7.4 独立 E2E 层

目标：消费当前保留的 e2e_pending 场景，不破坏 API 层口径。

计划：

- 定义独立 E2E Binding 和执行协议。
- 选择浏览器/移动端执行器。
- 建立 UI locator/页面对象等技术资产。
- 报告层合并追踪，但 API 与 E2E 结果独立判定。

不存在“把 UI 断言转换为接口断言”的中间方案。

### 7.5 AI 增强但保留人工门禁

目标：提升候选排序、断言建议和变更分析效率。

计划：

- AI 语义匹配 operation 候选。
- 基于 OpenAPI 和设计场景建议 Binding operations。
- 识别设计态场景中的混合可观测点。
- 生成评审摘要和风险提示。

AI 输出仍为 candidate，不能跳过 confirmed 门禁。

## 8. 测试策略

### 单元测试

- 配置 Schema、环境变量展开和路径越界。
- manifest 清理保护。
- 场景 ID、Scope 和 API/UI 混合分类。
- Binding 候选、confirmed 保留和编译阻断。
- 多接口顺序、Examples 和通用步骤。
- OpenAPI invalid fail-fast。
- case 无隐式断言。
- Schemathesis 命令和退出码。
- 权威报告与 e2e_pending 口径。

### 集成验证

- 外置 scaffold 流水线。
- OpenAPI → case/dataset。
- design Gherkin → Binding → compiled Feature。
- Behave dry-run 无 undefined steps。
- fixture 最小 HTTP/报告链路。

### 仓库安全验证

- 漂移词扫描。
- `git diff --check`。
- 确认真实配置和业务输出未入库。
- 确认指定用户业务资产未被自动迁移或改写。

## 9. 完成定义

本项目“接口自动化阶段完成”不以文件数量或百分比判断，而以以下证据判断：

- 正式运行无需仓库业务 fallback。
- 设计 Gherkin、Binding、执行 Feature 三层边界稳定。
- candidate 不能被误报为 confirmed 覆盖。
- UI-only 不会被接口通过掩盖。
- confirmed API 场景可从需求追踪到执行结果。
- OpenAPI、配置、数据、执行和报告失败均有明确非零状态或阻塞证据。
- 真实业务试点可重复运行，产物可安全清理和重建。
