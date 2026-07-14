# AI-BDD 通用步骤与 v2 Binding 协议

## 1. 分层

```text
逻辑层：Requirement / Scenario / Scope / assertion intent
  ↓ 人工确认
物理资产层：Binding / Case / Dataset / executable Feature
  ↓ 编译与执行
执行层：HTTP / OpenAPI validation / Execution / Report
```

设计态 Gherkin 是业务事实源；可执行 Feature 是可重复生成的技术资产。

## 2. Scenario 与 Scope

每个设计场景必须具有全局唯一 `@SCN-*`，并且只能有一个 Scope：

| 标签 | 内部值 | 行为 |
| --- | --- | --- |
| `@api` | `api` | 单 operation 或直接 API 证据，confirmed 后编译 |
| `@api-indirect` | `api_indirect` | 多 operation 或间接 API 证据，confirmed 后编译 |
| `@e2e-pending` | `e2e_pending` | 仅 UI/设备可观察，不编译、不计 API 成败 |
| `@unresolved` | `unresolved` | 边界或期望不清，阻断正式编译 |

API 与 UI 可观测结果不得混在一个场景中，也不存在“UI 断言自动转换为 API 断言”。

gherkin-official 负责解析 Feature、Rule、Background、Scenario、Scenario Outline、Examples、DocString 和 DataTable；框架不使用正则模拟 Gherkin AST。

## 3. Binding 状态

| 状态 | 含义 | 可编译 |
| --- | --- | --- |
| `candidate` | 机器候选，等待评审 | 否 |
| `confirmed` | 人工确认完整 operations 和 review | 是 |
| `blocked` | 缺 ID、接口、数据或规则 | 否 |
| `not_applicable` | 当前 API 层不适用 | 否 |

`confirmed` 必须包含 reviewer、ISO 时间和 notes。设计步骤、标签、Examples 或候选 operation 变化后，fingerprint 变化，旧确认必须失效。

## 4. 完整 operation identity

任何 Operation、Case、Dataset 和 Execution 都使用：

```yaml
source_id: catalog-api-a1b2c3d4
operation_id: getProduct
method: GET
path: /products/{productId}
```

仅 operationId 不具备全局唯一性。多 OpenAPI source 可以存在相同 operationId，但 Binding 必须声明 source_id、method 和 path。

## 5. v2 Binding

```yaml
version: "2.0"
schema_version: "2.0"
framework_version: "2.0.0"
source_feature: product.feature
bindings:
  - requirement:
      requirement_ids: [REQ-PRODUCT-001]
    scenario:
      scenario_id: SCN-PRODUCT-001
      name: 查询商品
      source_file: product.feature
    automation_scope: api
    binding_status: confirmed
    operations:
      - sequence: 1
        source_id: catalog-api-a1b2c3d4
        operation_id: getProduct
        method: GET
        path: /products/{productId}
        case_id: api.get_product
        dataset_id: api.get_product.positive
        assertions:
          - type: status_code
            expected: 200
          - type: schema
        extracts: []
    examples: []
    review:
      confirmed_by: reviewer
      confirmed_at: 2026-07-13T00:00:00Z
      notes: 已核对接口、数据与断言
    unresolved: []
```

`sequence` 在场景内唯一。编译时逐项核对 operation identity、Case identity、Dataset identity 和 Dataset 所属 Case。

## 6. Case 与 Dataset

Case 集合：

```yaml
schema_version: "2.0"
cases:
  api.get_product:
    schema_version: "2.0"
    openapi:
      source_id: catalog-api-a1b2c3d4
      operation_id: getProduct
      method: GET
      path: /products/{productId}
    request:
      method: GET
      path: /products/{productId}
    unresolved_fields: [path.productId]
```

Dataset 集合：

```yaml
schema_version: "2.0"
datasets:
  api.get_product.positive:
    schema_version: "2.0"
    case_id: api.get_product
    operation:
      source_id: catalog-api-a1b2c3d4
      operation_id: getProduct
      method: GET
      path: /products/{productId}
    expected_status_code: 200
    unresolved_fields: []
    values:
      productId: external-value
```

生成器只采用 OpenAPI 中显式的 `example`、`default`、`const`、`enum`。其他被请求模板引用的字段进入 `unresolved_fields`；`minimum` 等约束不能冒充样例。

Case 不保存响应 Schema。schema 断言在运行时根据 Case 的 operation identity 重新读取外置 OpenAPI，并由 openapi-core 校验 prepared request 和 response。

## 7. 通用步骤

当前正式通用步骤：

```gherkin
当 执行接口用例 "<case_id>"，操作序号 <sequence>
当 使用数据集 "<dataset_id>"、操作序号 <sequence> 执行接口用例 "<case_id>"
那么 响应状态码应为 <status_code>
那么 保存响应字段 "<jsonpath>" 为 "<parameter>"
那么 保存首个非空响应字段 "<jsonpath>" 为 "<parameter>"，否则提示 "<message>"
那么 响应字段 "<jsonpath>" 应等于 "<expected>"
那么 响应应符合 OpenAPI operation
```

所有接口执行步骤都必须显式提供 `sequence`。无 sequence 的旧步骤已删除，不再提供兼容注册。

## 8. Execution v2

每次 operation 执行生成独立记录：

```yaml
schema_version: "2.0"
execution_id: generated-uuid
scenario_id: SCN-PRODUCT-001
operation_sequence: 1
operation:
  source_id: catalog-api-a1b2c3d4
  operation_id: getProduct
  method: GET
  path: /products/{productId}
case_id: api.get_product
dataset_id: api.get_product.positive
scenario_status: passed
```

报告关联键是：

```text
scenario_id + operation_sequence + complete operation identity + case_id + dataset_id
```

请求构造失败仍记录 Execution，`error_stage=request_prepare`；敏感 header、Cookie、query、body 和异常文本在持久化前脱敏。

## 9. 正式门禁

- candidate 不能静默升级为 confirmed。
- 缺 Scenario ID、Scope、review 或 operations 均阻断。
- operation identity 任一字段不一致均阻断。
- Dataset 属于其他 Case 或仍含 unresolved_fields 时阻断。
- StrictUndefined 缺变量时不发送请求。
- HTTP 成功但断言失败时场景仍为 failed。
- e2e_pending 不并入 API passed/failed。
