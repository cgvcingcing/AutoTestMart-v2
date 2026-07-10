# 测试用例生成设计文档

## 1. 需求概述

## 2. 测试范围

### 2.1 范围内

### 2.2 范围外

### 2.3 信息不足

## 3. 需求要素抽取

| Element | Extracted content |
| --- | --- |
| Actor |  |
| Trigger |  |
| Preconditions |  |
| Inputs |  |
| Business rules |  |
| States |  |
| External dependencies |  |
| Acceptance criteria |  |

## 4. 需求特征分析

| Requirement feature | Evidence from requirement | Testing implication |
| --- | --- | --- |

## 5. 测试设计方法选择

| Method | Why selected | What it covers | Output type |
| --- | --- | --- | --- |

## 6. BDD 测试用例

```gherkin
@design-bdd
Feature: <业务能力名称>

  @SCN-<DOMAIN>-001 @REQ-001 @api @scenario @positive
  Scenario: <单一业务行为>
    Given <业务前置条件>
    When <业务参与者执行的动作>
    Then <可由接口直接观察、但尚未绑定具体接口的业务结果>
```

约束：每个场景必须有唯一稳定的 `@SCN-*`，并且只能选择 `@api`、`@api-indirect`、`@e2e-pending`、`@unresolved` 中的一个。不得写入 case_id、dataset_id、URL、HTTP 方法、operationId、JSONPath 或通用执行步骤。API 与 UI 可观测点必须拆成不同场景。

## 7. 覆盖矩阵

| Requirement / rule | Design method | Scenario ID | Scope | Binding status | Coverage status |
| --- | --- | --- | --- | --- | --- |

## 8. 风险、假设与待确认项

### 8.1 假设

### 8.2 待确认项

### 8.3 高风险场景

## 9. 评审清单

- [ ] 每条显式需求至少有一个场景覆盖。
- [ ] 存在范围约束时已覆盖边界值。
- [ ] 已覆盖正向和反向场景。
- [ ] 业务规则可追溯到 BDD 场景。
- [ ] 状态流转包含合法和非法流转。
- [ ] 相关场景已考虑重复提交、超时、并发、回调失败。
- [ ] 每个场景都有唯一稳定的 `@SCN-*`。
- [ ] 每个场景只标记一个可观测范围。
- [ ] API 与 UI 可观测点已拆分为不同场景。
- [ ] BDD 结果可观察，且未写入执行 Binding 细节。
- [ ] `@e2e-pending` 未被计为通过或失败。
