---
name: testcase-bdd-sdd
description: 分析同一需求下的 PRD、需求说明、验收标准、原型图和截图，澄清图文差异，依据证据选择测试设计方法，并产出可追溯、可评审的设计态 BDD/Gherkin。用户要求生成、补充、评审测试用例或检查需求覆盖时使用。
---

# 测试用例 BDD SDD Skill

## 用途

将需求证据转化为可评审的测试设计文档。本 Skill 只负责业务测试设计，不创建执行 Binding、API Case、Dataset、HTTP 请求或报告。

所有正式源材料和项目生成物都必须位于 AutoTestMart 框架仓库之外。不得把需求图片、业务 Feature、OpenAPI 文件、凭据或生成的 YAML 复制进框架项目。

## 必需输出

使用 `assets/output-template.md`，并包含：

1. 需求概述与范围。
2. 提取出的参与者、前置条件、输入、规则、状态、依赖和验收标准。
3. 需求特征分析。
4. 有需求证据支撑的测试设计方法选择。
5. 设计态 Gherkin。
6. 需求到 Scenario 的覆盖矩阵。
7. 风险、假设和待确认问题。
8. 评审清单。

## 工作流程

### 1. 规范化需求材料

同一 workspace 的需求材料视为同一个需求。存在原型图或截图时先分析图片中的方案、功能点、范围、对象、预期和异常场景，再用文档补全。不得用文档覆盖图片差异，也不得逐条打断分析；收集完全部冲突后一次请用户澄清，以澄清结论作为事实。

多张图片合并成同一份规范化结果。PDF、Word、图片或截图的规范化文件由编排层写入原材料目录的 `normalized/YYYYMMDD-NN.md`；本 Skill 只使用当前有效的证据，不负责绕过过期检查。

只提取有材料支撑的事实：

- 业务目标和参与者；
- 触发条件、前置条件、主流程、备选流程和失败流程；
- 输入约束和边界规则；
- 条件组合和优先级；
- 状态流转和权限；
- 外部依赖和一致性预期；
- 验收标准；
- 歧义、矛盾或缺失信息。

不得静默编造规则。推断必须标记为假设，缺失事实必须列为待确认问题。

只有 OpenAPI 而没有需求材料时停止设计。当前不把用户口头范围临时转换成敏捷接口测试需求。

### 2. 根据证据选择方法

需要进行详细选择时，读取 `references/method-selection.md`。

| 需求信号 | 主要方法 | 常用补充方法 |
| --- | --- | --- |
| 必填/选填/格式/类别 | 等价类划分（Equivalence Partitioning） | 边界值分析、错误推测 |
| 最小值/最大值/范围/日期/长度 | 边界值分析（Boundary Value Analysis） | 等价类划分 |
| 多个条件共同决定一个结果 | 判定表（Decision Table） | 因果关系分析 |
| 多步骤业务流程 | 场景法（Scenario Testing） | 错误推测 |
| 状态生命周期 | 状态迁移法（State Transition Testing） | 判定表 |
| 大量参数组合 | 成对组合/正交法（Pairwise/Orthogonal） | 基于风险的用例 |
| 重复/超时/并发/回调 | 错误推测（Error Guessing） | 场景法/状态迁移法 |

只使用能够由需求证据说明必要性的测试方法。

### 3. 设计 Gherkin

精确协议见 `references/bdd-gherkin.md`。

强制规则：

- 每个 Scenario 必须有一个全局唯一且稳定的 `@SCN-*` tag。
- 每个 Scenario 必须且只能有一个 scope tag：`@api`、`@api-indirect`、`@e2e-pending` 或 `@unresolved`。
- API 与 UI/设备可观测结果必须拆成不同 Scenario。
- 一个 Scenario 只验证一个业务行为。
- 预期结果必须是可观察的业务结果。
- 只有同一行为需要通过多组有意义的示例验证时，才使用 Scenario Outline。
- Rule、Background、DocString 和 DataTable 仅在能提升业务可读性时使用。

设计态输出禁止包含：

- `source_id`、operationId、method、URL 或 path；
- `case_id`、`dataset_id`、生成文件路径或执行序号；
- JSONPath、HTTP 状态断言、通用执行步骤或 OpenAPI schema 步骤；
- 凭据、token、客户数据或环境特定值；
- 把 Template 生成的脚手架描述为已经确认的需求理解。

这些信息属于下游 OpenAPI 资产生成、人工评审 Binding、编译和执行阶段。

### 4. 划分可观测范围

| Scope | 使用条件 | 下游行为 |
| --- | --- | --- |
| `@api` | 单个 API 响应可以直接证明业务结果 | 可进入人工评审的 API Binding |
| `@api-indirect` | 需要 API 序列或后续查询才能证明结果 | 可进入多操作 Binding |
| `@e2e-pending` | 只有 UI/设备行为可以证明结果 | 保留给独立 E2E 层处理 |
| `@unresolved` | 结果或可观测边界不明确 | 阻止正式 API 编译 |

不得把 UI 预期转换成 API 预期。应拆分 Scenario，并通过 Requirement ID 和 Scenario ID 保持追溯关系。

### 5. 评审覆盖

检查：

- 每条显式规则是否映射到一个或多个 Scenario ID；
- 适用时是否覆盖正向、反向、边界、状态、权限和依赖风险；
- 是否不存在带多个 scope tag 的 Scenario；
- 是否不存在混合 API 与 UI 结果的 Scenario；
- 设计态 Gherkin 是否没有泄漏执行层标识；
- 未解决事实是否清晰可见，且没有被报告为已覆盖或已通过。

## 框架交接

下游 AutoTestMart-v2 流程为：

```text
已评审的设计态 Gherkin
  + OpenAPI operation index
  → candidate Binding
  → 具备完整 operation identity 的人工确认 operations
  + OpenAPI 生成的 Case/Dataset
  → 严格校验与编译
  → 编译后的可执行 Feature
  → 执行与严格报告
```

本 Skill 在生成 candidate Binding 之前结束。它可以指出流程需要 OpenAPI、外部数据或环境信息，但不得伪造这些资产。
