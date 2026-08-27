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

`confirmed` 必须包含 reviewer、ISO 时间、notes 和匹配当前可执行内容的 `reviewed_fingerprint`。该指纹只能由 `binding approve` 在人工核对后生成；operation、assertion、effect、database mutation、Examples 或其他受评审内容变化后，旧确认立即无效。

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
        effect:
          classification: read_only
          reason: GET operation
    examples: []
    review:
      confirmed_by: reviewer
      confirmed_at: 2026-07-13T00:00:00Z
      notes: 已核对接口、数据与断言
      reviewed_fingerprint: <binding approve 生成的 64 位 SHA-256>
    unresolved: []
```

`sequence` 在场景内唯一。编译时逐项核对 operation identity、Case identity、Dataset identity、Dataset 所属 Case 和 reviewed_fingerprint。设计态 Outline 会编译为带稳定 `@ATM-EXAMPLE-NNN` tag 的独立可执行 Scenario，Execution 直接记录 `scenario_instance_id`，不从 case/dataset 反推 example。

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

生成器只采用 OpenAPI 中显式的 `example`、`default`、`const`、`enum`。其他被请求模板引用的字段进入 `unresolved_fields`；`minimum` 等约束不能冒充样例。批量业务数据通过受控造数生成（见《受控造数使用手册》），产物以 `generated_data` 证据引用，不在此自动填充。

Case 不保存响应 Schema。schema 断言在运行时根据 Case 的 operation identity 使用外置 OpenAPI，并由 openapi-core 校验 prepared request 和 response；同一正式 run 只构建一次 operation index，并按 OpenAPI source 复用 validator，下一次 run 重新加载外置规范。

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
run_id: run-20300101T000000Z-a1b2c3d4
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
request: {}
response_body: {}
response_headers: {}
response_media_type: application/json
```

报告关联键是：

```text
scenario_id + operation_sequence + complete operation identity + case_id + dataset_id
```

请求构造失败仍记录 Execution，`error_stage=request_prepare`；敏感 header、Cookie、query、body 和异常文本在持久化前脱敏。

成功 Operation 的 `timings_ms` 只保存 Case/Dataset 加载、请求构造、HTTP、响应解析、OpenAPI 校验和总耗时，不包含请求值或响应内容。正式 run 在 run 目录生成 `performance_summary.yaml`，用于区分预检、编译、dry-run、正式执行和报告耗时；dry-run 失败时不会形成正式 run 或性能文件。

`run_id` 隔离不同正式执行。`response_body` 是受策略控制的可选证据：`include_response_body=false` 时字段不持久化；超过大小上限或为二进制时只保存元数据和 SHA-256。响应 header 与响应 body 使用同一递归脱敏边界。正式 run 的 Execution、质量报告和 Allure 证据在 manifest 中登记为 `cleanup: false`，普通 `clean` 不删除；由项目的数据保留制度在归档、审计期结束后显式处置。

报告同时保留三种身份：

```text
Scenario ID               设计覆盖身份
Scenario Instance ID      Scenario ID + Outline example identity
Execution ID              单次 operation 调用身份
```

Scenario Instance 最终状态互斥：`failed/broken` 优先于 `skipped`；全部 operation 通过才为 `passed`；通过与未执行混合标为 `incomplete`。

## 9. 正式门禁

- candidate 不能静默升级为 confirmed。
- 缺 Scenario ID、Scope、review 或 operations 均阻断。
- operation identity 任一字段不一致均阻断。
- Dataset 属于其他 Case 或仍含 unresolved_fields 时阻断。
- StrictUndefined 缺变量时不发送请求。
- HTTP 成功但断言失败时场景仍为 failed。
- e2e_pending 不并入 API passed/failed。
- G5 只表示资产一致性校验、compile 和 dry-run 通过，不包含正式 HTTP 执行结果。
- 每次正式执行必须消费一份与资产、环境、副作用、tags 和 Allure 参数一致的一次性人工确认。
- `environment.kind=release` 禁止正式执行。
- G9 要求 Execution summary、performance summary、latest-run 和六类 run 隔离报告的项目、需求、环境及 run_id 一致。
