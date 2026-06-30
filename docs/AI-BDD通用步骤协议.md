# AI-BDD 通用步骤协议

## 1. 协议目标

该协议用于约束 AI 生成 BDD/Gherkin 用例时可使用的步骤模板。

目标：

- `.feature` 文件可直接进入 behave 执行链路。
- 新增业务场景时不新增专用 Python step。
- AI 只生成固定模板步骤、case_id、dataset_id、断言和提取规则。
- 业务差异放在接口用例 YAML、数据集、OpenAPI 映射中表达。

## 2. AI 生成 feature 的硬性规则

AI 生成 `.feature` 时必须遵守：

- 必须使用 `# language: zh-CN`。
- 必须使用中文 Gherkin 关键字：`功能`、`场景`、`场景大纲`、`例子`、`当`、`那么`、`并且`。
- 必须带可追踪标签，例如 `@REQ-xxx`、`@positive`、`@negative`、`@boundary`。
- 接口执行必须引用 `case_id`，不能把 URL、header、body 直接写在 feature 里。
- 参数化优先使用 `场景大纲 + 例子`，复杂数据放到 `test_data/datasets/`。
- 不允许 AI 创造未登记的新步骤。
- 不确定的需求、接口或断言必须标记为待确认，不能静默猜测。

## 3. 当前已登记通用步骤

### 3.1 执行接口用例

```gherkin
当 执行接口用例 "auth.login_success"
```

用途：

- 读取 `test_data/cases/` 中对应 `case_id` 的接口用例。
- 渲染变量。
- 发送请求。
- 保存响应到上下文。

当前状态：

- 已实现并接入 behave 执行链路。
- 由 `features/steps/api_steps.py` 调用 `bdd_framework/request_runner.py` 执行。
- 统一走真实 HTTP 请求，环境配置从 `test_data/env/real.yaml` 读取。

### 3.2 使用数据集执行接口用例

```gherkin
当 使用数据集 "auth.wrong_password" 执行接口用例 "auth.login_failed"
```

用途：

- 读取接口用例。
- 读取数据集。
- 合并运行期参数。
- 渲染请求并执行。

当前状态：

- 已实现并接入 behave 执行链路。
- 支持读取 `test_data/datasets/` 中的参数化数据。
- 支持合并运行期参数、环境参数和数据集参数，并通过 Jinja2 渲染请求。

### 3.3 断言响应状态码

```gherkin
那么 响应状态码应为 200
```

用途：

- 校验上一次接口响应状态码。

当前状态：

- 已实现并接入 behave 执行链路。
- 支持断言上一步接口执行结果中的 `status_code`。

### 3.4 保存响应字段

```gherkin
并且 保存响应字段 "$..access_token" 为 "access_token"
```

用途：

- 使用 JSONPath 从响应中提取字段。
- 保存到运行期参数。
- 后续接口可引用。

当前状态：

- 已实现并接入 behave 执行链路。
- 使用 JSONPath 从响应体提取字段，并保存到运行期参数。

### 3.5 断言响应字段

```gherkin
并且 响应字段 "$..success" 应等于 "true"
```

用途：

- 使用 JSONPath 提取字段并和预期值比较。

当前状态：

- 已实现并接入 behave 执行链路。
- 使用 JSONPath 提取实际值，并和预期值比较。

### 3.6 保存首个非空响应字段

```gherkin
并且 保存首个非空响应字段 "$..productCode" 为 "product_code"，否则提示 "测试环境缺少可用商品数据"
```

用途：

- 用于真实环境前置数据发现。
- 使用 JSONPath 从响应中提取候选字段。
- 自动选择第一个非空值并保存到运行期参数。
- 如果没有提取到非空值，按指定提示失败。

当前状态：

- 已实现并接入 behave 执行链路。
- 适用于列表查询后提取商品编码、订单号、ID 等后续接口必需参数。

### 3.7 断言响应体符合 OpenAPI schema

```gherkin
并且 响应体应符合 OpenAPI schema
```

用途：

- 读取接口用例中的 `schema_assert.response_schema`。
- 根据接口用例中的 `openapi.source` 解析 `$ref`。
- 校验响应体是否符合 OpenAPI response schema。

当前状态：

- 已实现并接入 behave 执行链路。
- 支持 `$ref`、`allOf`、`object`、`array`、`required` 和基础类型校验。

## 4. 推荐 feature 模板

```gherkin
# language: zh-CN
@ai-generated @api @module
功能: <功能名称>
  为了 <业务目标>
  作为 <角色>
  我希望 <能力或价值>

  @REQ-001 @scenario @positive
  场景: <正向场景名称>
    当 执行接口用例 "<case_id>"
    那么 响应状态码应为 200
    并且 保存响应字段 "$..id" 为 "id"

  @REQ-002 @equivalence @negative
  场景大纲: <参数化场景名称>
    当 使用数据集 "<dataset_id>" 执行接口用例 "<case_id>"
    那么 响应状态码应为 <status_code>
    并且 响应体应符合 OpenAPI schema

    例子:
      | dataset_id | status_code |
      | xxx.valid  | 200         |
      | xxx.empty  | 400         |
```

## 5. 禁止生成的步骤形态

AI 不应生成：

```gherkin
当 调用登录接口
当 请求 /passport/account/login/v2
当 使用账号 user1 密码 123456 登录
那么 登录成功
那么 返回正确
那么 页面显示成功
```

原因：

- 这些步骤不可复用。
- 会导致每个业务都要新增 Python step。
- URL、账号、密码等实现细节应放到接口用例和数据集中。
- “正确”“成功”等断言不够可观察。

## 6. 后续可扩展步骤池

后续阶段可按需登记，但登记后必须写入本协议：

```gherkin
假如 已加载 OpenAPI 文档 "<openapi_id>"
当 根据场景 "<scenario_id>" 匹配 OpenAPI 接口
那么 应匹配到 operationId "<operation_id>"
并且 匹配置信度应不低于 <confidence>
并且 数据库查询 "<sql_id>" 结果应满足 "<assertion_id>"
```

扩展原则：

- 步骤必须通用。
- 步骤必须面向测试意图，不面向某个业务硬编码。
- 新步骤必须有执行引擎支撑。
- 新步骤必须能被 AI 稳定套用。
