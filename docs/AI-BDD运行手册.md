# AutoTestMart-v2 运行手册

## 1. 前置条件

- Python 3.11 或更高版本。
- Python 虚拟环境位于项目仓库外。
- 正式配置和 `workspace.root` 位于项目仓库外；配置只接受这一种工作区声明方式。
- OpenAPI、需求、设计 Feature、数据和凭据不进入仓库。

```bash
python3 -m venv /absolute/path/to/venvs/autotestmart-v2
/absolute/path/to/venvs/autotestmart-v2/bin/python -m pip install --upgrade pip
/absolute/path/to/venvs/autotestmart-v2/bin/python -m pip install -e '.[dev]'
```

`dev` 已包含契约测试、数据库、Excel、报告和测试依赖。发布 wheel 的默认安装只提供 HTTP/BDD 核心能力；生产环境按需安装 `ai`、`contract`、`database`、`excel`、`reporting` 或 `full` extra。

如使用 LiteLLM：

```bash
/absolute/path/to/venvs/autotestmart-v2/bin/python -m pip install -e '.[dev,ai]'
```

## 2. 外置工作区

建议物理布局：

```text
/external/autotestmart/
  ai-bdd.yaml
  input/
    openapi/
    requirements/raw/
    requirements/normalized/
    bdd-design/
    data/
```

推荐配置为：

```yaml
workspace:
  root: /external/autotestmart
```

框架自动派生 `input`、`generated`、`runtime` 和 `reports`，后三个目录不存在时自动创建。工作区模型严格拒绝其他根目录字段，避免同一项目出现两套物理布局。

测试人员只需在 `input/requirements` 和 `input/openapi` 放入需求材料、接口文档；Codex 完成需求澄清并经 G2 确认后，再把设计态 Gherkin 写入 `input/bdd-design`，该目录不要求测试人员预先准备业务用例。

复制日常接口测试最小模板：

```bash
cp config/templates/ai-bdd-workspace.yaml /external/autotestmart/ai-bdd.yaml
```

最小模板之外的字段都有面向当前测试环境的默认值。只有使用数据库、外部数据源、代理、严格证书校验、客户端证书或 AI provider 时，才参考 `config/templates/ai-bdd-workspace-full.yaml` 增加对应模块。

统一鉴权 token 可以直接写在仓库外正式配置中：

```yaml
environment:
  base_url: https://test.example.com
  headers:
    Authorization: Bearer replace-with-test-token
```

直接填写的 token 会保存在该 YAML 中，因此文件不得提交到框架仓库，并应限制本机读取权限。`${TEST_TOKEN}` 只是可选的环境变量写法，不是强制要求。`environment.variables` 也没有内置 `tenant_id`；只有 Case/Dataset 模板明确引用某个业务变量时才需要配置。

普通 HTTP/HTTPS 不需要配置 TLS。HTTP 不涉及 TLS；当前框架仅用于测试环境，未声明 `transport.tls` 时 HTTPS 默认使用 `verify=false`，证书链、自签名证书和主机证书问题不会阻断执行。该设置不绕过 HTTP 状态、OpenAPI 或业务断言。需要恢复严格校验时，在高级配置中显式设置 `transport.tls.verify: true`，或由环境管理员提供 CA/客户端证书。

配置中的 `${ENV_NAME}` 在加载时展开；缺失环境变量会立即失败。真实 token、证书和代理配置只能来自外部配置或环境。`environment.base_url` 只允许 http/https 基础地址与可选路径，不得包含 userinfo、query 或 fragment；认证信息必须通过外置 header 注入，动态参数由 Case/Dataset 提供。

## 3. 命令约定

```bash
ATM=/absolute/path/to/venvs/autotestmart-v2/bin/autotestmart
CFG=/external/autotestmart/ai-bdd.yaml
```

也可设置：

```bash
export AI_BDD_CONFIG="$CFG"
```

### 3.1 校验与准备

```bash
$ATM --config "$CFG" validate
$ATM --config "$CFG" prepare
```

`validate` 校验 v2 配置、路径边界、OpenAPI 文档和 operation 索引。正式配置加载时会自动创建外置 `generated/runtime/reports`，`prepare` 可用于显式初始化。

### 3.2 生成上游设计脚手架

```bash
$ATM --config "$CFG" scaffold
$ATM --config "$CFG" scaffold /external/autotestmart/input/requirements/raw/requirement.md --name requirement
```

- raw requirement 会生成 clarification、normalized PRD 和 BDD scaffold。
- normalized PRD 输入只生成 BDD scaffold。
- Template provider 只复述输入并生成待填结构，标记 `scaffold: true`、`@template-scaffold` 和 `@unresolved`。
- 图片、原型图等材料必须先在仓库外经 OCR/AI 转成文本；框架不读取仓库内图片。
- scaffold 位于 `<workspace>/generated`，必须经人工评审后复制或发布到 `inputs.bdd_design` 指向的目录，不能直接执行。

### 3.3 生成 OpenAPI 执行资产

```bash
$ATM --config "$CFG" generate
$ATM --config "$CFG" generate --source-id SOURCE --operation-id OPERATION
```

生成 v2 Case/Dataset 时：

- openapi-spec-validator 先验证原始文档。
- operation identity 为 `source_id + operation_id + method + path`；缺失 operationId 时生成稳定 ID。
- 支持本地 `$ref` 和用于生成的保守 `allOf` 合并。
- request scaffold 遇到外部或循环 `$ref`、无效 JSON Pointer、`oneOf`、`anyOf` 和 `discriminator` 时明确失败，不做猜测性降级。
- response operation index 允许在递归边界保留本地 `$ref`，避免为只读响应 schema 无限展开；运行时仍由 openapi-core 使用原始 OpenAPI 校验真实响应。
- JSON、form-urlencoded、multipart 分别写入对应请求字段。
- 无显式 `example/default/const/enum` 的被引用请求字段进入 `unresolved_fields`。
- binary multipart 字段不会在项目中生成固定文件。
- multipart 文件路径只能指向 `<workspace>/input`，真实路径和符号链接解析后越界都会阻断；不同 parameter location 的同名字段不会被静默删除。
- Case 只保存请求模板和 operation identity，不嵌入响应 Schema。

### 3.4 生成并确认 Binding

```bash
$ATM --config "$CFG" binding generate
```

候选匹配使用 RapidFuzz 和配置化权重，只生成 `candidate`、`blocked` 或 `not_applicable`。人工确认时必须：

1. 核对 `source_id`、`operation_id`、`method`、`path`。
2. 按业务顺序填写唯一的 `sequence`。
3. 选择与 operation identity 完全一致的 `case_id` 和可选 `dataset_id`。
4. 明确 assertions 和 extracts。
5. 为非 GET/HEAD/OPTIONS operation 显式填写 `effect.classification` 与理由；database mutation 不得标记只读。
6. 执行以下命令原子写入 `confirmed_by`、ISO `confirmed_at`、`notes` 和当前内容的 `reviewed_fingerprint`，不得手工伪造指纹。

```bash
$ATM --config "$CFG" binding approve SCN-PRODUCT-001 \
  --reviewer '<测试人员>' --note '<接口、数据、断言和副作用确认结论>'
```

```bash
$ATM --config "$CFG" binding validate
```

该命令校验 Binding v2 结构；跨 OpenAPI/Case/Dataset 的完整存在性和归属门禁在 `compile` 阶段执行。

### 3.5 编译

```bash
$ATM --config "$CFG" compile
```

默认阻断 candidate、blocked、unresolved、缺失资产、identity 不一致和未解决 Dataset。仅调试时可使用 `--allow-unresolved`，不得作为正式口径。

### 3.6 执行

```bash
$ATM --config "$CFG" run
$ATM --config "$CFG" run --tags '@smoke'
$ATM --config "$CFG" run --allure
$ATM --config "$CFG" run --no-allure
```

- CLI 从 wheel 内的 `bdd_framework.behave_support` 安装通用 hooks/steps，不依赖仓库级运行资产。
- requests.Session 应用连接池、timeout、Retry、TLS、client certificate、proxy 和 trust_env 策略，并在同一正式 run 的 Scenario 间复用；Scenario 参数仍逐场景隔离。
- StrictUndefined 在发送请求前阻断缺失模板变量。
- openapi-core 以外置 OpenAPI 为事实源，对 prepared request 和真实 response 做 operation 级校验；如显式启用兼容规则，则只校验受控转换后的内存副本。
- Spring/Java 兼容默认关闭，不根据 `info.description` 猜测。启用时 Java placeholder 与 nullable 属性分别显式配置，nullable 只接受 `Schema.property` 精确白名单；不会改写原始 OpenAPI。
- 每个 operation 生成独立 `execution_id`；请求构造失败也保留带 `error_stage` 的 Execution 记录。
- 每次正式执行生成独立 `run_id`，Execution summary、Allure results 和质量报告均按 run 隔离；持久化使用同目录临时文件和原子替换。
- Case/Dataset 和静态 YAML/JSON/CSV/Excel 数据源在同一 run 内只校验加载一次；含 `sql_query` 的动态数据源按 Operation 重新读取。OpenAPI index 与每个 source 的运行时 validator 在同一 run 内复用。
- `runtime/runs/<run_id>/performance_summary.yaml` 记录 Pipeline 阶段耗时；Execution 的 `timings_ms` 记录 Operation 内部耗时，字段均为非敏感统计元数据。
- `security.redaction.include_response_body=false` 时不写入响应体；开启时，响应头和响应体都会脱敏，脱敏后超出 `max_response_body_bytes` 的响应只保留大小与摘要，二进制只保留元数据。
- 默认不启用 Allure；安装 `autotestmart[reporting]` 后使用 `--allure` 显式生成外置 Allure results，`--no-allure` 用于明确关闭。

### 3.7 报告

```bash
$ATM --config "$CFG" report                 # 使用 runtime/latest-execution.yaml
$ATM --config "$CFG" report --run-id RUN_ID # 指定隔离 run
```

输出包括：

- `requirement_execution_trace_matrix.csv`
- `binding_candidate_debug_matrix.csv`
- `coverage_summary.md`
- `human_execution_report.md`
- `failed_cases.md`
- `unified_quality_report.md`

`run` 在 summary 完整存在后更新 `runtime/latest-execution.yaml`；`report` 始终把正式报告写入 `quality_reports/runs/<run_id>/`，六类报告全部完成后才更新 `quality_reports/latest-run.yaml`。缺少 summary 时直接失败，不生成伪 `not_run` 报告。

报告分三层：Scenario ID 统计设计覆盖；Scenario Instance 按 Outline example 独立统计且最终状态互斥；Operation 行保留请求、响应、断言和完整 execution identity。Binding 与 Execution 只按完整严格键关联，不使用场景名或 case 名猜测。

### 3.8 Schemathesis

```bash
$ATM --config "$CFG" contract
$ATM --config "$CFG" contract --checks all
```

Schemathesis 是补充式契约探索，不替代人工确认的业务 Binding。`environment.base_url` 和 `contract --base-url` 使用同一安全门禁，均不得包含 userinfo、query 或 fragment。控制台命令中的 header 值、URL userinfo 与敏感 query/fragment 参数会脱敏，NDJSON 写入外置报告目录。

### 3.9 清理

```bash
$ATM --config "$CFG" clean --dry-run
$ATM --config "$CFG" clean
```

只处理 manifest 中登记、位于 `<workspace>/generated`、`<workspace>/runtime` 或 `<workspace>/reports` 且 `cleanup: true` 的条目。输入、人工 Binding、设计草稿和正式 run 证据均标记为 `cleanup: false`，不会被普通 clean 猜测删除；审计保留期结束后应按项目批准的归档/删除流程处置。

## 4. 推荐执行顺序

```text
validate → prepare → scaffold（可选）→ 人工评审设计态 Gherkin
→ generate → binding generate → 人工填写 operations → binding approve
→ binding validate → compile → run → report → contract（可选）
```

### 4.1 Codex AI 多轮闭环

在 Codex 对话中提出“读取该 workspace 的需求和接口文档并完成接口自动化测试”等目标后，项目 `AGENTS.md` 会路由到 `autotestmart-ai-orchestrator` Skill。确定性命令顺序为：

```bash
$ATM --config "$CFG" ai init
$ATM --config "$CFG" ai status --json-output
# Codex 分析并提问；测试人员明确确认后：
$ATM --config "$CFG" ai approve G1 --reviewer '<测试人员>' --note '<需求确认结论>'
# Codex 按 testcase-bdd-sdd Skill 设计用例；测试人员明确确认后：
$ATM --config "$CFG" ai approve G2 --reviewer '<测试人员>' --note '<设计确认结论>'
$ATM --config "$CFG" ai prepare
# 人工填写 candidate Binding；测试人员执行 binding approve，Codex 不能代替确认
$ATM --config "$CFG" ai refresh
# Codex 基于明确证据修正 referenced Case/Dataset；测试人员确认后：
$ATM --config "$CFG" ai approve G4 --reviewer '<测试人员>' --note '<数据证据与差异>'
$ATM --config "$CFG" ai pipeline
```

`ai status` 只读取现有 `state.yaml`。它不会刷新输入哈希或改写状态；尚未初始化时返回受控 CLI 错误。人工修改外置输入、Binding 或数据后使用 `ai refresh`；`ai init`、`ai approve`、`ai prepare`、`ai failure-note` 和 `ai pipeline` 也会显式刷新并原子写入状态。
`ai status --json-output` 中的 `last_refresh_duration_ms` 是最近一次门禁刷新耗时；正式 run 的阶段和 Operation 耗时分别见 `performance_summary.yaml` 与 Execution `timings_ms`。
对于已经通过 G9 的会话，`ai refresh` 会重新校验 `last_run_id` 对应的 Execution summary、`latest-run`、六类 run 隔离报告和内容指纹；证据缺失或被改写会立即阻断 G9。`ai pipeline` 在 G9 blocked 时返回非零退出码，即使 Behave 本身返回 0。

如果存在非只读/未知 HTTP operation、数据库写能力或 database mutation，G6 还需要单独人工确认。带 `--tags` 的部分执行不会通过完整闭环 G9。失败后先执行：

```bash
$ATM --config "$CFG" ai failure-note \
  --cause '<证据支持的根因>' \
  --action '<不修改业务预期的受控修正>' \
  --evidence '/absolute/path/to/evidence'
```

随后根据变更重新通过自动失效的门禁，再运行 `ai pipeline`。失败迭代默认最多 2 次；G9 未通过时不得宣称测试闭环完成。

## 5. 常见阻断

| 现象 | 原因与处理 |
| --- | --- |
| 未指定配置 | 使用 `--config` 或 `AI_BDD_CONFIG` |
| 配置或 root 在仓库内 | 移到仓库外 |
| workspace 出现未声明字段 | 只保留必填的 `workspace.root` |
| OpenAPI 重复 operationId | 在同一 source 内修正规范；跨 source 使用完整 identity |
| 无 Scenario ID 或 Scope | 修订设计态 Gherkin |
| confirmed 失效 | OpenAPI、设计、候选或 examples 已变化；先重新执行 `ai prepare`，再重新评审 Binding 和测试数据 |
| Case/Dataset identity 不一致 | 重新生成资产并修正 Binding |
| `unresolved_fields` 非空 | 从外部数据或人工评审提供明确值 |
| 请求未发出 | 检查 StrictUndefined、TLS、代理和外部数据 |
| 无 Schemathesis | 在当前外置 Python 环境安装 `autotestmart[contract]`；仓库开发环境可安装 `.[dev]` |

## 6. 入口约束

`autotestmart` Click CLI 是唯一正式入口；正式编排位于包内应用服务，CLI 只承担参数解析、用户输出和退出码转换。仓库不提供平行入口或业务运行资产层。
