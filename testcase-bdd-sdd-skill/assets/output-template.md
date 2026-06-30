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
Feature:
```

## 7. 覆盖矩阵

| Requirement / rule | Design method | BDD scenarios | Coverage status |
| --- | --- | --- | --- |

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
- [ ] BDD 步骤可执行、可观察。
