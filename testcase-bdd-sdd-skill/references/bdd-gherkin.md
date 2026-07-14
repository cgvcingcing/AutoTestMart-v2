# 设计态 BDD/Gherkin 协议

## 角色

设计态 Gherkin 用于表达业务行为。它不是可执行 API Feature，不得包含下游 Binding 或传输层细节。

## 结构

使用 `gherkin-official` 支持的标准 Gherkin 结构：

- 使用 `Feature` 表达一项业务能力；
- 使用 `Rule` 表达一条业务规则；
- 仅在存在共享业务前置条件时使用 `Background`；
- 使用 `Scenario` 表达一个具体业务行为；
- 使用 `Scenario Outline` 和 `Examples` 表达有业务意义的数据变化；
- 使用 `DocString` 和 `DataTable` 承载可读的业务内容。

## 强制 tag

每个 Scenario 必须具备：

1. 一个全局唯一且稳定的 Scenario ID，例如 `@SCN-ORDER-001`；
2. 一个或多个追溯 tag，例如 `@REQ-ORDER-01`；
3. 且只能有一个 scope tag：
   - `@api`；
   - `@api-indirect`；
   - `@e2e-pending`；
   - `@unresolved`；
4. 可选的测试设计方法和风险 tag。

## 编写规则

- `Given` 描述业务状态或前置条件。
- `When` 描述一个参与者动作或业务事件。
- `Then` 描述一个可观察的业务结果。
- 一个 Scenario 只验证一个业务行为和一个可观测边界。
- 当业务值本身有意义时，使用具体示例，不使用抽象占位符。
- 假设和未解决问题必须与已确认业务行为分开记录。

## 有效示例

```gherkin
@design-bdd
Feature: 商品查询

  Rule: 已存在商品可以被查询

    @SCN-PRODUCT-001 @REQ-PRODUCT-01 @api @positive
    Scenario: 查询存在的商品
      Given 商品已存在并可售
      When 用户查询该商品
      Then 返回该商品的可售业务信息

    @SCN-PRODUCT-002 @REQ-PRODUCT-02 @e2e-pending @ui
    Scenario: 页面展示商品可售标识
      Given 商品已存在并可售
      When 用户打开商品详情页
      Then 页面展示可售标识
```

即使 API 响应和 UI 展示属于同一业务流程，也必须拆分为不同 Scenario。

## Scenario Outline

当所有数据行验证同一条规则时使用 Scenario Outline：

```gherkin
@design-bdd
Feature: 订单金额校验

  @SCN-ORDER-AMOUNT-001 @REQ-ORDER-03 @api @boundary
  Scenario Outline: 订单金额边界校验
    Given 用户准备提交金额为 <amount> 的订单
    When 用户提交订单
    Then 系统给出 <result>

    Examples:
      | amount | result |
      | 0.01   | 接受订单 |
      | 0      | 拒绝订单并说明金额必须大于零 |
```

## 禁止内容

不得包含：

- HTTP 方法、URL、OpenAPI 来源、operationId 或 operation 序列；
- Case 或 Dataset 标识；
- JSONPath 或传输层断言；
- “执行 API 用例”或“响应符合 OpenAPI operation”之类的通用步骤；
- 密钥、真实账号或环境特定数据。

这些内容只能在人工确认具备完整 operation identity 的 v2 Binding 后编译生成。

## 评审清单

- Scenario ID 全局唯一且稳定。
- 每个 Scenario 只包含一个 scope tag。
- API 与 UI 可观测结果没有混合。
- 预期结果可以观察，并可追溯到需求证据。
- Scenario Outline 的所有数据行表达同一条规则。
- 设计态源文件没有执行层细节。
- 未知信息保持显式未解决状态。
