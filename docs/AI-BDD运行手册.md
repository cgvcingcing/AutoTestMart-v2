# AI-BDD 运行手册

## 1. 当前运行模型

项目当前只覆盖接口自动化阶段，采用“设计与执行分层、正式资产全部外置”的运行模型：

```text
外置需求 / 范式 PRD / OpenAPI / 环境配置 / 数据源
  → 设计态业务 Gherkin
  → automation_scope 分类
  → OpenAPI operation 候选
  → 人工评审 Scenario Binding
  → confirmed Binding
  → case + dataset + 执行态 Feature
  → Behave 参数化 HTTP 执行
  → Allure + 质量覆盖报告
```

设计态 Gherkin 不直接写接口 URL、case_id、dataset_id、JSONPath 或通用执行步骤。执行态 Feature 是编译产物，不应手工维护。

## 2. 环境准备

```bash
python3 -m venv venv
venv/bin/pip install -r requirements-bdd.txt
```

可选安装 Allure CLI。未安装时仍会生成 Allure results，只跳过 HTML 生成。

## 3. 建立外置工作区

建议目录：

```text
/external-workspace/
├── ai-bdd.yaml
├── inputs/
│   ├── requirements/raw/
│   ├── requirements/normalized/
│   ├── bdd-design/
│   ├── openapi/
│   └── data/
├── generated/
│   ├── clarification/
│   ├── normalized-prd/
│   ├── bdd-design/
│   ├── bindings/
│   ├── executable-features/
│   ├── cases/
│   └── datasets/
├── runtime/
└── reports/
```

输入与生成产物必须分目录。实际目录名可通过配置调整。

复制脱敏示例并修改：

```bash
cp config/examples/ai-bdd-workspace.example.yaml /external-workspace/ai-bdd.yaml
```

正式配置必须在仓库外。仓库内只版本控制：

- `config/examples/ai-bdd-workspace.example.yaml`：脱敏结构示例。
- `config/schema/ai-bdd-workspace.schema.json`：配置校验 Schema。

## 4. 外置配置契约

```yaml
version: "1.0"

workspace:
  input_root: /external-workspace/inputs
  generated_root: /external-workspace/generated
  runtime_root: /external-workspace/runtime
  report_root: /external-workspace/reports

inputs:
  raw_requirements:
    - requirements/raw
  normalized_prd:
    - requirements/normalized
  openapi:
    - openapi

outputs:
  clarification: clarification
  normalized_prd: normalized-prd
  bdd_design: bdd-design
  bindings: bindings
  executable_features: executable-features
  cases: cases
  datasets: datasets
  quality_reports: quality-coverage
  allure_results: allure-results
  allure_report: allure-report

environment:
  base_url: https://test.example.com
  headers:
    Authorization: Bearer ${TEST_TOKEN}

data_sources: []
dataset_templates: {}

behavior:
  clean_before_run: true
  allow_project_fallback: false
  fail_on_missing_input: true
  fail_on_invalid_openapi: true
  fail_on_unresolved_binding: true
```

配置中的 `${NAME}` 在加载时从进程环境变量展开；变量缺失会立即失败。所有相对路径分别基于对应 root 解析，并在任何读写前进行越界检查。input/generated/runtime/report 四个 root 不得相同或互相嵌套；正式配置文件本身也必须位于仓库外。

选择配置的方式：

```bash
venv/bin/python scripts/run_ai_bdd_pipeline.py --config /external-workspace/ai-bdd.yaml
```

或：

```bash
export AI_BDD_CONFIG=/external-workspace/ai-bdd.yaml
venv/bin/python scripts/run_ai_bdd_pipeline.py
```

不得同时使用 `--config` 和 `--project-fixtures`。`--project-fixtures` 只用于框架自动化测试，不是正式业务 fallback。

## 5. 生成上游设计资产

模板化上游脚本只读取外置 `inputs.raw_requirements` 中的 `.md` / `.txt`：

```bash
venv/bin/python scripts/run_ai_artifact_pipeline.py --config /external-workspace/ai-bdd.yaml
```

也可指定输入根目录内的单一文件：

```bash
venv/bin/python scripts/run_ai_artifact_pipeline.py \
  /external-workspace/inputs/requirements/raw/search.md \
  --config /external-workspace/ai-bdd.yaml
```

图片等原始材料需先由 AI/OCR 归一化为文本或 Markdown。该脚本生成 clarification、范式 PRD 草稿和带 `@SCN-DRAFT-001 @unresolved` 的设计态 Gherkin scaffold；正式业务场景应由测试用例 Skill 基于范式 PRD 细化。这些属于可人工评审资产，manifest 登记为 `cleanup: false`，默认清理不会删除。

## 6. 设计态业务 Gherkin

每个 Scenario 必须：

- 有唯一、稳定的 `@SCN-*`。
- 可追溯到一个或多个 `@REQ-*`。
- 只选择一个 Scope：`@api`、`@api-indirect`、`@e2e-pending`、`@unresolved`。
- 只描述业务前置、动作和可观察结果。
- API 与 UI 可观测点分成不同场景。

示例：

```gherkin
# language: zh-CN
@design-bdd
功能: 商品搜索

  @SCN-SEARCH-001 @REQ-SEARCH-001 @api @positive
  场景: 有匹配商品时返回可购买商品
    假如 商品目录中存在可购买的目标商品
    当 用户按完整商品名称搜索
    那么 搜索结果应包含该商品的业务标识和可购买状态

  @SCN-SEARCH-002 @REQ-SEARCH-001 @e2e-pending
  场景: 搜索结果卡片展示活动角标
    假如 目标商品参加活动
    当 用户在页面搜索该商品
    那么 商品卡片应展示活动角标
```

第二个场景不转换为接口断言，当前阶段状态为 `e2e_pending`。

## 7. 生成与评审 Binding

一键流水线会先生成或刷新 Binding；也可单独运行：

```bash
AI_BDD_CONFIG=/external-workspace/ai-bdd.yaml \
venv/bin/python scripts/generate_openapi_artifacts.py

AI_BDD_CONFIG=/external-workspace/ai-bdd.yaml \
venv/bin/python scripts/generate_scenario_bindings.py
```

首次生成的 API Binding 只能是 `candidate` 或 `blocked`，不会自动变成 `confirmed`。人工评审时需要：

1. 核对 `operation_candidates` 的 method、path、operationId 和匹配理由。
2. 在 `operations` 中按真实业务顺序填写 case、dataset、extracts、assertions。
3. 将 `binding_status` 改为 `confirmed`。
4. 填写 `review.confirmed_by`、`confirmed_at` 和必要说明。

示例：

```yaml
binding_status: confirmed
automation_scope: api_indirect
operations:
  - sequence: 1
    operation_id: createSearchSession
    case_id: api.create_search_session
    dataset_id: api.create_search_session.positive
    extracts:
      - jsonpath: $.sessionId
        parameter: session_id
    assertions:
      - type: status_code
        expected: 200
      - type: schema
  - sequence: 2
    operation_id: getSearchResults
    case_id: api.get_search_results
    dataset_id: api.get_search_results.positive
    assertions:
      - type: status_code
        expected: 200
      - type: jsonpath_equals
        jsonpath: $.items[0].available
        expected: true
review:
  confirmed_by: tester
  confirmed_at: 2026-07-10
  notes: 已核对接口文档与测试环境
```

重新生成候选时，同一 `scenario_id` 的 confirmed operations、examples、review 和 unresolved 会被保留。Binding 登记为 `cleanup: false`，例行清理不会删除人工决策。

## 8. 编译与执行

完整命令：

```bash
venv/bin/python scripts/run_ai_bdd_pipeline.py --config /external-workspace/ai-bdd.yaml
```

流程顺序：

1. 校验外置配置与必需输入。
2. 按 manifest 清理允许清理的历史产物。
3. 校验 OpenAPI，生成 case/dataset，不按 operation 直接生成正式执行 Feature。
4. 生成或刷新 Binding。
5. 只编译 confirmed 的 API/API-indirect Binding。
6. 将 Behave 通用支持复制到外置执行目录。
7. 执行 Behave dry-run，确保没有 undefined steps。
8. 执行真实 HTTP 测试并生成 Allure results。
9. 生成权威质量报告和统一报告。
10. 本机有 Allure CLI 时生成 HTML。

严格模式下，API 场景的 `candidate`、`blocked`、`unresolved` 会阻断编译；`e2e_pending` 会跳过但不阻断接口执行。

## 9. Schemathesis 契约测试

```bash
venv/bin/python scripts/run_schemathesis_contract.py \
  --config /external-workspace/ai-bdd.yaml
```

脚本调用 Schemathesis 4.x 时使用 `--url`，输出 NDJSON 和 `summary.yaml`，并保留非零退出码；包装脚本仍提供 base URL 临时覆盖选项。

## 10. 清理策略

```bash
venv/bin/python scripts/clean_ai_bdd_artifacts.py \
  --config /external-workspace/ai-bdd.yaml
```

清理只处理 `generation-manifest.yaml` 中登记、位于 generated/runtime/report root 且 `cleanup: true` 的条目。它不会扫描并删除未知文件，也不会删除 confirmed Binding；清理后 manifest 会继续保留所有 `cleanup: false` 的审计记录。

流水线参数 `--no-clean` 可跳过本轮清理。

## 11. 报告与状态口径

主要报告：

- `requirement_execution_trace_matrix.csv`：权威追踪链。
- `binding_candidate_debug_matrix.csv`：候选调试信息，不代表真实覆盖。
- `coverage_summary.md`：设计、Binding、执行覆盖概览。
- `human_execution_report.md`：人类可读执行明细。
- `failed_cases.md`：失败根因聚合。
- `unified_quality_report.md`：统一总览。

权威链路为：

```text
Requirement → Design Scenario → automation_scope → binding_status
→ confirmed Operations → case/dataset → Execution
```

`e2e_pending` 独立统计，不计 passed、failed 或 API not_run。

## 12. 常见故障

| 现象 | 原因 | 处理 |
| --- | --- | --- |
| 未指定外置配置 | 未传 `--config` 且未设置 `AI_BDD_CONFIG` | 明确选择外置配置 |
| 配置引用变量缺失 | `${ENV}` 未设置 | 设置环境变量后重试 |
| OpenAPI 校验失败 | 文档结构或引用无效 | 修复 OpenAPI，不绕过校验 |
| 未发现设计态 Gherkin | `outputs.bdd_design` 目录为空 | 先生成或放入设计态 Feature |
| candidate 阻断编译 | Binding 尚未人工确认 | 核对 operations 后改为 confirmed |
| API/UI 混合场景 blocked | 单场景同时含接口和页面断言 | 拆成两个稳定场景 ID |
| schema 断言失败 | 响应与 OpenAPI response schema 不一致 | 判断实现缺陷或文档漂移 |
| 无 Allure HTML | 未安装 Allure CLI | 使用 results 或安装 CLI 后生成 |
