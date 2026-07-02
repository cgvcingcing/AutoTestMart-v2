# AI-BDD 运行手册

## 1. 当前主线状态

当前项目已经具备第一版 AI-BDD 接口自动化闭环：

```text
BDD feature
  -> 通用 behave step
  -> 接口用例 YAML
  -> 数据集 YAML
  -> 真实 HTTP 执行
  -> JSONPath 提取
  -> 状态码/字段断言
  -> OpenAPI operation 匹配
  -> 质量覆盖报告
  -> Allure 报告
```

当前主线定位为接口自动化执行框架。业务输入和运行输出建议外置，项目内只保留框架、解析、生成、执行和报告能力。

外置输入：

- OpenAPI 文档：由 `test_data/env/real.yaml` 的 `artifact_paths.input.openapi` 配置
- 外置数据源：由 `test_data/env/real.yaml` 的 `data_sources` 配置

外置输出：

- feature/case/dataset/reports：由 `test_data/env/real.yaml` 的 `artifact_paths.output.root` 统一配置

## 2. 环境准备

项目已创建本地虚拟环境：

```bash
venv/
```

依赖清单：

```bash
requirements-bdd.txt
```

如需重新安装：

```bash
venv/bin/python -m pip install -r requirements-bdd.txt
```

## 3. 一键运行

```bash
venv/bin/python scripts/run_ai_bdd_pipeline.py
```

该命令会依次执行：

1. 读取 `real.yaml` 中配置的外置 OpenAPI 和外置数据源。
2. 按 `artifact_paths.output.root` 清理并创建外置输出目录。
3. 根据 OpenAPI schema 生成参数化数据集。
4. 从 OpenAPI 自动生成 feature/case/dataset 到外置输出目录。
5. 按 `dataset_templates` 同步 feature Examples。
6. 执行 behave 接口自动化。
7. 输出 Allure 结果、质量覆盖报告和统一质量报告。
8. 如果本机安装了 Allure CLI，生成 Allure HTML 报告。

示例配置：

```yaml
env:
  artifact_paths:
    input:
      openapi:
        - "/Users/gongcong/Downloads/complete-reward-api.openapi.json"
    output:
      root: "/Users/gongcong/Downloads/autotestmart-output"
      clean_before_run: true
      features: "features/generated_openapi"
      cases: "test_data/cases"
      datasets: "test_data/datasets"
      reports: "reports"
```

输出目录示例：

```text
/Users/gongcong/Downloads/autotestmart-output/
  features/generated_openapi/
  test_data/cases/
  test_data/datasets/
  reports/allure-results/
  reports/allure-report/
  reports/quality_coverage/
```

如需保留上次输出，不清理外置输出目录：

```bash
venv/bin/python scripts/run_ai_bdd_pipeline.py --no-clean
```

### 3.1 清理本地运行产物

正式跑新需求前，如需清理上一次 AI-BDD 生成产物：

```bash
venv/bin/python scripts/clean_ai_bdd_artifacts.py
```

如需先预览清理范围：

```bash
venv/bin/python scripts/clean_ai_bdd_artifacts.py --dry-run
```

如果 `real.yaml` 配置了 `artifact_paths.output.root`，该脚本会清理该外置输出目录。

如果没有配置外置输出目录，该脚本会清理项目内 Allure 结果、质量报告、Python 缓存，以及 OpenAPI/generated feature/test_data 下生成的接口自动化资产。因此它的职责是“清理 AI-BDD 生成产物”，不是只清理 runtime outputs。

旧命名兼容入口仍保留：

```bash
venv/bin/python scripts/clean_runtime_outputs.py --dry-run
```

保留：

- `test_data/env/real.yaml`
- `test_data/env/real.example.yaml`
- `test_data/README.md`
- 各目录 `.gitkeep`
- `features/steps/` 和 `features/environment.py`
- `api_specs/README.md`

## 4. 分步运行

### 4.1 生成 OpenAPI 数据集

```bash
venv/bin/python scripts/generate_openapi_datasets.py
```

输出位置由 `test_data/env/real.yaml` 的 `artifact_paths.output.datasets` 决定；未配置外置输出时回退到：

```text
test_data/datasets/openapi_generated_datasets.yaml
```

### 4.2 执行 behave

执行 AI/人工生成的 feature：

```bash
venv/bin/behave features/generated -f pretty
```

执行 OpenAPI 自动生成的 feature（项目内 fallback 模式）：

```bash
venv/bin/behave features/generated_openapi -f pretty
```

如果配置了外置输出目录，推荐使用一键脚本执行；它会自动把 `features/environment.py` 和通用 steps 复制到外置 feature 根目录，并执行外置 feature。

### 4.3 执行 behave 并生成 Allure 结果

```bash
venv/bin/behave features/generated features/generated_openapi \
  -f allure_behave.formatter:AllureFormatter \
  -o reports/allure-results \
  -f pretty
```

### 4.4 生成质量覆盖报告

```bash
venv/bin/python scripts/generate_quality_report.py
```

输出：

```text
reports/quality_coverage/coverage_summary.md
reports/quality_coverage/scenario_api_trace_matrix.csv
reports/quality_coverage/matcher_debug_matrix.csv
reports/quality_coverage/human_execution_report.md
reports/quality_coverage/failed_cases.md
```

### 4.5 生成 Allure HTML 报告

如果本机有 Allure CLI：

```bash
allure generate reports/allure-results -o reports/allure-report --clean
```

## 5. 当前通用步骤

当前 AI 生成 `.feature` 时允许使用：

```gherkin
当 执行接口用例 "<case_id>"
当 使用数据集 "<dataset_id>" 执行接口用例 "<case_id>"
那么 响应状态码应为 <status_code>
并且 保存响应字段 "<jsonpath>" 为 "<param_name>"
并且 保存首个非空响应字段 "<jsonpath>" 为 "<param_name>"，否则提示 "<empty_message>"
并且 响应字段 "<jsonpath>" 应等于 "<expected_value>"
并且 响应体应符合 OpenAPI schema
```

详细规则见：

```text
docs/AI-BDD通用步骤协议.md
```

## 6. 如何接入真实业务

### 6.1 放入真实 OpenAPI

把真实 OpenAPI 文档放到：

```text
api_specs/openapi/
```

要求：

- 尽量有 `operationId`
- 尽量有 `tags`
- 尽量有 `summary`
- 尽量有 requestBody schema
- 尽量有 responses schema
- 鉴权写在 securitySchemes 中

### 6.2 放入或生成 feature

AI 生成的 feature 放到：

```text
features/generated/
```

必须使用通用步骤协议中的步骤。

如果只想先验证 OpenAPI 自身能力，可以不手写 feature，直接运行：

```bash
venv/bin/python scripts/generate_openapi_artifacts.py
```

该命令会基于 `real.yaml.artifact_paths.input.openapi` 配置的 OpenAPI 自动生成产物；未配置外置输入时回退读取 `api_specs/openapi/`。输出目录由 `real.yaml.artifact_paths.output` 决定，未配置外置输出时回退到：

```text
features/generated_openapi/
test_data/cases/openapi_*_cases.yaml
test_data/datasets/openapi_*_datasets.yaml
```

### 6.3 新增或调整接口用例

在 `test_data/cases/` 增加 YAML，或使用 OpenAPI 自动生成的 `openapi_*_cases.yaml` 后再按真实业务调整：

```yaml
cases:
  user.login_success:
    request:
      method: POST
      url: "{{ base_url }}/api/login"
      headers:
        Content-Type: application/json
      json:
        username: "{{ username }}"
        password: "{{ password }}"
    assert:
      status_code: 200
```

接口用例统一走真实 HTTP 请求。`base_url` 和通用鉴权头统一放在 `test_data/env/real.yaml`，case 中的 headers 会与环境 headers 合并，case headers 优先。

注意：当前 case YAML 中的 `extract` 字段不会被执行器自动处理。响应字段提取应使用通用 Gherkin 步骤：

```gherkin
并且 保存响应字段 "$..access_token" 为 "access_token"
```

### 6.4 新增或调整数据集

在 `test_data/datasets/` 增加 YAML，或使用 OpenAPI 自动生成的 `openapi_*_datasets.yaml` 后再按真实业务调整：

```yaml
datasets:
  user.login_success:
    username: "测试账号"
    password: "测试密码"
```

也可以在 `test_data/env/real.yaml` 中配置外置数据源：

```yaml
env:
  base_url: "http://真实测试环境"
  headers:
    Authorization: ""
  data_sources:
    - name: product_entities
      type: yaml
      path: "/path/to/product_entities.yaml"
```

外置数据源支持直接 datasets：

```yaml
datasets:
  product.detail.normal:
    productCode: 1555
    needTotal: true
    expected_status_code: 200
```

也支持业务实体和映射：

```yaml
entities:
  products:
    normal:
      product_code: 1555
      need_total: true

datasets:
  product.detail.normal:
    entity: products.normal
    expected_status_code: 200
    values:
      needTotal: true

operation_mappings:
  findProductUsingGET__svc_products_productCode:
    productCode: entity.product_code
    needTotal: values.needTotal
    expected_status_code: expected_status_code
```

当前外置数据源支持 `yaml`、`yaml_dir`、`json`、`json_dir`、`json_sql_export`、`csv`、`csv_dir`、`excel`、`excel_dir`。数据库查询型数据源规划在第三阶段。

OpenAPI 自动生成的 `Scenario Outline Examples` 当前使用以下通用字段：

```gherkin
| case_id | title | dataset_id | input_summary | expected_result | coverage | status_code |
```

字段含义：

- `case_id`：接口用例 ID，用于追踪到 case YAML。
- `title`：数据行的人类可读标题。
- `dataset_id`：数据集 ID，用于执行时加载参数。
- `input_summary`：关键输入数据摘要。
- `expected_result`：执行前可知的预期结果。
- `coverage`：质量覆盖类型，例如 positive、equivalence_empty、negative_required。
- `status_code`：状态码断言入参。

执行后产生的 `actual_result`、`assertion_result`、`failure_root_cause` 会进入 `human_execution_report.md` 和 `failed_cases.md`，不写入 Examples。

CSV 数据源示例：

```yaml
env:
  data_sources:
    - name: product_codes
      type: csv
      path: "/path/to/product_codes.csv"
      table: product_codes
```

Excel 数据源示例：

```yaml
env:
  data_sources:
    - name: product_codes
      type: excel
      path: "/path/to/product_codes.xlsx"
      table: product_codes
      sheet: "Sheet1"
```

CSV/Excel 第一行作为字段名，每一行作为一组参数数据；`dataset_templates.source.name` 引用 `table` 名称。

对于 SQL 查询导出的 JSON，可使用统一配置直接展开参数化数据：

```yaml
env:
  base_url: "http://真实测试环境"
  headers:
    Authorization: ""
  data_sources:
    - name: product_codes
      type: json_sql_export
      path: "/Users/gongcong/Downloads/091201产品数据.json"
      table: product_codes
  dataset_templates:
    product.detail:
      operation_id: findProductUsingGET__svc_products_productCode
      dataset_prefix: product.detail
      source:
        name: product_codes
        field: ProductCode
      mapping:
        productCode: ProductCode
        needTotal:
          const: true
        expected_status_code:
          const: 200
      expand:
        mode: rows
        limit: 3
```

`limit: 3` 表示只展开前 3 条数据验证；改为 `limit: 0` 表示展开全部数据。

参数化与数据源能力当前状态见 `docs/AI-BDD项目进度与任务管控表.md` 的“6D. 参数化与数据源当前状态”。

如果调整了 `dataset_templates.expand.limit` 或更换了数据源，可同步 feature 的 Examples：

```bash
venv/bin/python scripts/sync_feature_examples.py <feature目录>
```

例如项目内 fallback 模式：

```bash
venv/bin/python scripts/sync_feature_examples.py features/generated_openapi
```

### 6.5 清理旧运行产物

正式执行新业务前建议运行：

```bash
venv/bin/python scripts/clean_ai_bdd_artifacts.py
```

该命令会保留 `test_data/env/real.yaml`、`test_data/env/real.example.yaml`、README 和 `.gitkeep`。

配置了 `artifact_paths.output.root` 时，会清理外置输出目录。未配置外置输出目录时，会清理项目内 `test_data/cases`、`test_data/datasets`、`test_data/external_sources`、`features/generated*`、`api_specs/openapi` 下的生成文件，以及报告和缓存。

执行前可先预览：

```bash
venv/bin/python scripts/clean_ai_bdd_artifacts.py --dry-run
```

### 6.6 执行主线链路

```bash
venv/bin/python scripts/run_ai_bdd_pipeline.py
```

## 7. 当前限制

- 当前主线没有内置业务示例，需先放入真实 OpenAPI、feature、case 或 dataset。
- 真实接口执行需要真实 base_url、账号、密码、鉴权规则。
- OpenAPI 匹配当前是规则化可审查匹配，后续可接入 AI 语义匹配增强。
- Schemathesis 已安装，并提供 `scripts/run_schemathesis_contract.py`，真实契约测试需要真实服务 base_url。
- 质量覆盖报告当前已合并 behave 最终场景状态；失败原因聚合已输出到 `failed_cases.md`，blocked/skipped 的细分原因仍可继续增强。

## 7.1 OpenAPI 自动生成

生成所有 OpenAPI operation 的可执行产物：

```bash
venv/bin/python scripts/generate_openapi_artifacts.py
```

只生成某一个 operation：

```bash
venv/bin/python scripts/generate_openapi_artifacts.py \
  --operation-id findFlashSaleSessionUsingGET__api_flash-sale_v2_session
```

输出位置由 `test_data/env/real.yaml` 的 `artifact_paths.output` 决定；未配置外置输出时回退到：

```text
features/generated_openapi/
test_data/cases/openapi_*_cases.yaml
test_data/datasets/openapi_*_datasets.yaml
```

## 7.2 真实环境执行入口

复制并修改：

```text
test_data/env/real.example.yaml
```

真实环境配置统一放在：

```text
test_data/env/real.yaml
```

执行：

```bash
venv/bin/python scripts/run_ai_bdd_pipeline.py
```

如需手动执行项目内 fallback feature，可使用：

```bash
venv/bin/behave features/generated_openapi -f pretty
```

## 8. Schemathesis 契约测试

真实服务可访问时运行：

```bash
venv/bin/python scripts/run_schemathesis_contract.py \
  api_specs/openapi/<your-service>.openapi.yaml \
  --base-url http://真实测试环境
```

如果你的 OpenAPI 是 JSON 文件，也可以传入：

```bash
venv/bin/python scripts/run_schemathesis_contract.py \
  api_specs/openapi/<your-service>.openapi.json \
  --base-url http://真实测试环境
```
