# AI-BDD 通用步骤与 Binding 编译协议

## 1. 协议边界

本协议只约束接口自动化执行层，不约束测试用例 Skill 的业务表达。

```text
设计态业务 Gherkin
  ↓ 场景分类与人工确认 Binding
Binding：operation sequence + case/dataset + extracts + assertions
  ↓ 编译
执行态 Feature：Behave 通用步骤
```

设计态场景是测试设计事实源；执行态 Feature 是可重新生成的技术产物。不得要求业务测试设计者在设计态 Gherkin 中直接写通用执行步骤。

## 2. Scope 协议

| 设计标签 | 内部值 | 含义 | 接口编译行为 |
| --- | --- | --- | --- |
| `@api` | `api` | 单个接口响应可直接观察业务结果 | confirmed 后编译 |
| `@api-indirect` | `api_indirect` | 需多接口顺序或后续查询观察 | confirmed 后编译 |
| `@e2e-pending` | `e2e_pending` | 仅 UI/设备端可观察 | 保留，不编译，不计接口成败 |
| `@unresolved` | `unresolved` | 可观测边界或期望不清晰 | 阻断并要求澄清 |

同时包含 API 与 UI 可观测点的场景属于 `unresolved`，必须拆分。当前没有“UI 断言转接口断言”协议，也不应建立这种转换。

## 3. Binding 状态

| 状态 | 含义 | 是否可编译 |
| --- | --- | --- |
| `candidate` | 机器生成候选，等待人工核对 | 否 |
| `confirmed` | 人工确认 operations、数据和断言 | 是，仅 API/API-indirect |
| `blocked` | 缺接口、缺场景 ID、混合范围或其他阻塞 | 否 |
| `not_applicable` | 当前接口阶段不适用，通常为 e2e_pending | 否 |

候选匹配不能静默升级为 confirmed。

## 4. Binding 执行字段

每个 confirmed Binding 的 `operations` 是有序数组：

```yaml
operations:
  - sequence: 1
    operation_id: createOrder
    case_id: api.create_order
    dataset_id: api.create_order.positive
    extracts:
      - jsonpath: $.data.orderId
        parameter: order_id
    assertions:
      - type: status_code
        expected: 201
      - type: schema
  - sequence: 2
    operation_id: getOrder
    case_id: api.get_order
    dataset_id: api.get_order.positive
    assertions:
      - type: jsonpath_equals
        jsonpath: $.data.id
        expected: "<order_id>"
```

字段职责：

| 字段 | 职责 |
| --- | --- |
| `sequence` | 多接口执行顺序 |
| `operation_id` | 审计和追踪使用的 OpenAPI operationId |
| `case_id` | 执行请求模板标识 |
| `dataset_id` | 参数化数据标识，可省略 |
| `extracts` | 从当前响应提取运行期参数 |
| `assertions` | 当前 operation 的显式断言 |
| `examples` | 为 `<placeholder>` 提供场景大纲数据 |

case YAML 只保存请求和 OpenAPI 元数据，不保存与 Binding 并行的隐式业务断言。

## 5. 支持的断言

### 5.1 状态码

Binding：

```yaml
- type: status_code
  expected: 200
```

编译结果：

```gherkin
那么 响应状态码应为 200
```

### 5.2 JSONPath 等值

Binding：

```yaml
- type: jsonpath_equals
  jsonpath: $.data.status
  expected: success
```

编译结果：

```gherkin
那么 响应字段 "$.data.status" 应等于 "success"
```

### 5.3 OpenAPI schema

Binding：

```yaml
- type: schema
```

编译结果：

```gherkin
那么 响应体应符合 OpenAPI schema
```

执行器从 case 的 `openapi.source` 和 `openapi.response_schema` 读取 schema。当前递归校验支持本地 `$ref`、`allOf`、object 的 required/properties、array items，以及 string/integer/number/boolean 基础类型；其他 OpenAPI/JSON Schema 关键字尚不保证被执行层校验，完整契约风险由 Schemathesis 补充发现。

## 6. 支持的提取

### 6.1 单值提取

```yaml
extracts:
  - jsonpath: $.data.id
    parameter: resource_id
```

```gherkin
那么 保存响应字段 "$.data.id" 为 "resource_id"
```

### 6.2 首个非空值

```yaml
extracts:
  - jsonpath: $..id
    parameter: resource_id
    first_non_empty: true
    empty_message: 未找到业务资源
```

```gherkin
那么 保存首个非空响应字段 "$..id" 为 "resource_id"，否则提示 "未找到业务资源"
```

提取值进入运行期参数，可由后续 case/dataset 的 Jinja2 模板引用。

## 7. 完整通用步骤集合

当前 `features/steps/api_steps.py` 只提供：

```gherkin
当 执行接口用例 "<case_id>"
当 使用数据集 "<dataset_id>" 执行接口用例 "<case_id>"
那么 响应状态码应为 <integer>
那么 保存响应字段 "<jsonpath>" 为 "<parameter>"
那么 保存首个非空响应字段 "<jsonpath>" 为 "<parameter>"，否则提示 "<message>"
那么 响应字段 "<jsonpath>" 应等于 "<expected>"
那么 响应体应符合 OpenAPI schema
```

编译器会把同一 operation 的首条断言/提取写为“那么”，后续写为“并且”。

## 8. 参数化协议

当 case_id、dataset_id 或断言值中使用 `<column>` 时，Binding 必须提供非空 `examples`，且每行包含所有被引用列：

```yaml
operations:
  - sequence: 1
    case_id: api.search
    dataset_id: api.search.<dataset_kind>
    assertions:
      - type: status_code
        expected: "<expected_status>"
examples:
  - dataset_kind: positive
    expected_status: 200
  - dataset_kind: invalid
    expected_status: 400
```

若存在占位符但缺 Examples，或 Examples 从未被任何执行字段引用，编译失败。

## 9. 执行态 Feature 示例

```gherkin
# language: zh-CN
@ai-compiled @api @binding-confirmed
功能: search.feature 已确认接口自动化执行
  该文件由设计态 Gherkin 与人工确认 Binding 编译生成，不应手工维护

  @compiled @api @SCN-SEARCH-001 @REQ-SEARCH-001
  场景: 有匹配商品时返回可购买商品
    当 使用数据集 "api.search.positive" 执行接口用例 "api.search"
    那么 响应状态码应为 200
    并且 响应字段 "$.items[0].available" 应等于 "true"
    并且 响应体应符合 OpenAPI schema
```

这类文件只能由编译器生成。若需改变业务测试意图，修改设计态 Gherkin；若需改变接口映射或技术断言，修改并评审 Binding。

## 10. 禁止项

- 不在设计态业务 Gherkin 中出现 case_id、dataset_id、URL、operationId、JSONPath 或通用执行步骤。
- 不把 UI-only 断言改写成接口字段断言。
- 不因某个接口返回成功而把含 UI 断言的混合业务场景整体计为 passed。
- 不手工维护编译生成的执行态 Feature。
- 不把机器候选矩阵当作权威执行映射。
- 不在 case YAML 中建立与 Binding 冲突的隐式断言。
