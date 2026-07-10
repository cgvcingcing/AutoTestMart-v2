# AI-BDD 项目进度与任务管控表

## 1. 当前基线

本表以当前实际实现为准，不使用主观完成百分比。

已确定架构：

```text
设计态业务 Gherkin（事实源）
  → Scope
  → Scenario Binding（人工确认）
  → case/dataset/执行断言
  → 执行态 Feature（编译产物）
  → HTTP 执行与报告
```

## 2. 已完成能力

| 能力 | 状态 | 验收口径 |
| --- | --- | --- |
| 外置工作区配置 | 已实现 | 正式运行只接受 `--config` / `AI_BDD_CONFIG` |
| 配置 Schema | 已实现 | Draft 2020-12 校验，禁止 project fallback |
| 环境变量展开 | 已实现 | `${ENV}` 缺失 fail-fast |
| 输入/生成/运行/报告隔离 | 已实现 | 四个 root 独立解析并越界保护 |
| manifest 安全清理 | 已实现 | 只清理登记且 `cleanup: true` 的产物 |
| 设计态 Gherkin 解析 | 已实现 | Feature 标签继承、Examples、稳定场景 ID |
| Scope 分类 | 已实现 | api/api_indirect/e2e_pending/unresolved |
| 混合 API/UI 防误判 | 已实现 | 混合场景直接 unresolved，要求拆分 |
| OpenAPI fail-fast | 已实现 | 无效 OpenAPI 抛出校验异常 |
| operation 候选匹配 | 已实现 | 生成可解释候选，不自动 confirmed |
| Scenario Binding | 已实现 | candidate/confirmed/blocked/not_applicable |
| confirmed 决策保留 | 已实现 | 刷新 Binding 不覆盖人工 operations/review |
| 多接口编排 | 已实现 | `sequence` 顺序、提取和后续参数传递 |
| 参数化编译 | 已实现 | Binding examples 编译为 Scenario Outline |
| 通用步骤执行 | 已实现 | 状态码、JSONPath、schema、字段提取 |
| case/dataset 生成 | 已实现 | OpenAPI 生成请求资产，不直接承担业务设计 |
| Schemathesis 4.x | 已实现 | `--url`、NDJSON、summary、保留退出码 |
| 权威质量追踪 | 已实现 | Requirement → Scenario → Binding → Operation → Execution |
| E2E pending 统计 | 已实现 | 独立统计，不计接口 passed/failed |
| Allure 执行证据 | 已实现 | request/response 附件与结果目录 |
| 上游设计 scaffold | 已实现 | 外置文本输入，产出 clarification/PRD/design Gherkin |
| 测试用例 Skill 分层契约 | 已对齐 | 只输出设计态业务 Gherkin |

## 3. 当前限制

| 限制 | 当前处理 | 后续方向 |
| --- | --- | --- |
| 尚无 UI/E2E 执行层 | UI-only 标记 `e2e_pending` | 引入独立 E2E Binding 与执行器 |
| operation 匹配为规则化候选 | 必须人工确认 | 可增加 AI 语义排序，但仍保留确认门禁 |
| 上游脚本是模板化 scaffold | 由测试用例 Skill 细化 | 接入可审计模型提供方 |
| Binding 结构为代码校验 | 校验稳定最小契约 | 增加独立 JSON Schema 与编辑辅助 |
| 数据构造能力受 OpenAPI 质量影响 | 无效文档 fail-fast | 增加文档质量门禁和 lint |
| 当前不直接连接业务数据库 | 读取外置 YAML/JSON/CSV/Excel 或 SQL 导出 JSON | 在安全审计和只读权限明确后再评估连接器 |
| 响应 schema 执行器只覆盖常用子集 | 支持本地 ref、allOf、对象、数组和基础类型 | 评估采用完整 OpenAPI schema 校验实现 |
| 实际环境稳定性不由框架保证 | 报告 failed/blocked | 增加环境探活、数据准备与回收策略 |

## 4. 下一阶段任务

### P0：真实业务试运行

| 任务 | 验收标准 |
| --- | --- |
| 建立仓库外业务工作区 | 无真实配置、token、输入或报告进入 Git |
| 接入真实范式 PRD 与设计态 Gherkin | 每个场景具备稳定 ID、REQ 和单一 Scope |
| 接入真实 OpenAPI | 文档校验通过，operationId 可审查 |
| 完成人工 Binding 评审 | API 场景均为 confirmed 或有明确 blocked 原因 |
| 执行最小业务闭环 | dry-run、HTTP、Allure、质量报告全部生成 |
| 校验追踪完整性 | confirmed 场景可追溯到 operation/case/dataset/result |

### P1：Binding 治理

| 任务 | 验收标准 |
| --- | --- |
| 增加 Binding JSON Schema | 编辑前可验证字段、枚举和断言类型 |
| 增加变更差异报告 | OpenAPI 或设计场景变化时提示 confirmed Binding 风险 |
| 增加 reviewer 门禁 | confirmed 必须具备 reviewer 和确认时间 |
| 增加 operation 存在性校验 | Binding 中 operationId 必须存在于当前 OpenAPI |

### P1：数据与环境治理

| 任务 | 验收标准 |
| --- | --- |
| 数据准备/回收协议 | 场景可声明 fixture 生命周期并生成证据 |
| 密钥注入规范 | 只从安全环境变量或密钥系统读取 |
| 环境预检 | base URL、鉴权、依赖服务可用性有明确阻塞报告 |
| 并发隔离 | 多运行实例的 runtime 参数与产物互不污染 |

### P2：E2E 独立层

| 任务 | 验收标准 |
| --- | --- |
| 定义 E2E Binding | 不复用 API Binding 冒充 UI 断言 |
| 引入浏览器/设备执行器 | 可消费 `e2e_pending` 的设计场景 |
| 合并跨层报告 | API 与 E2E 分别执行、统一追踪，状态不相互掩盖 |

## 5. 质量门禁

### 设计门禁

- 每个 Scenario 有唯一稳定 `@SCN-*`。
- 每个 Scenario 只选择一个 Scope。
- API/UI 混合断言已拆分。
- Then 是可观察业务结果，不泄漏执行协议。
- 不明确内容标为 unresolved，不静默编造。

### Binding 门禁

- 机器候选不能视为 confirmed。
- confirmed API Binding 至少有一个 operation 和 case_id。
- 多接口顺序明确，提取参数能被后续步骤消费。
- 显式断言与业务场景意图一致。
- reviewer、时间和说明可审计。

### 执行门禁

- OpenAPI 校验通过。
- 编译后的 Feature dry-run 无 undefined step。
- failed、blocked、not_run、e2e_pending 不计为 passed。
- Schemathesis 非零退出码不能被吞掉。
- 报告与执行产物登记 manifest。

### 仓库门禁

- 真实配置、token、业务输入和外置输出不得入库。
- 脱敏 example 和 JSON Schema 保持版本控制。
- 不使用仓库业务目录作为正式 fallback。
- 不修改人工确认 Binding 的清理属性。

## 6. 例行验证命令

```bash
venv/bin/python -m pytest -q
venv/bin/python -m compileall -q bdd_framework scripts features tests
venv/bin/pip check
git diff --check
```

框架 fixture：

```bash
venv/bin/python scripts/run_ai_bdd_pipeline.py --project-fixtures
```

fixture 只验证框架，不代表真实业务完成。

## 7. 变更记录要求

每次改变以下内容时必须同步代码、测试和文档：

- 外置配置字段或默认值。
- Scenario ID/Scope/Binding 状态协议。
- 支持的 assertion/extract 类型。
- case/dataset 结构。
- 报告文件名和指标口径。
- Schemathesis 或 Behave CLI 参数。
- 生成产物与清理策略。
