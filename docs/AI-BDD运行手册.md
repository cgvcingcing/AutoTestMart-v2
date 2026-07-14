# AutoTestMart-v2 运行手册

## 1. 前置条件

- Python 3.11 或更高版本。
- Python 虚拟环境位于项目仓库外。
- 正式配置和 `workspace.root` 位于项目仓库外；旧四 root 配置仍兼容。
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

框架自动派生 `input`、`generated`、`runtime` 和 `reports`，后三个目录不存在时自动创建。兼容模式仍可完整配置 `input_root/generated_root/runtime_root/report_root`，但不能与 `workspace.root` 混用；四个兼容 root 仍必须互相隔离。

测试人员只需在 `input/requirements` 和 `input/openapi` 放入需求材料、接口文档；Codex 完成需求澄清并经 G2 确认后，再把设计态 Gherkin 写入 `input/bdd-design`，该目录不要求测试人员预先准备业务用例。

复制完整 v2 配置模板：

```bash
cp config/templates/ai-bdd-workspace.yaml /external/autotestmart/ai-bdd.yaml
```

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

`validate` 校验 v2 配置、路径边界、OpenAPI 文档和 operation 索引。正式配置加载时会自动创建外置 generated/runtime/report roots，`prepare` 可用于显式初始化。

### 3.2 生成上游设计脚手架

```bash
$ATM --config "$CFG" scaffold
$ATM --config "$CFG" scaffold /external/autotestmart/input/requirements/raw/requirement.md --name requirement
```

- raw requirement 会生成 clarification、normalized PRD 和 BDD scaffold。
- normalized PRD 输入只生成 BDD scaffold。
- Template provider 只复述输入并生成待填结构，标记 `scaffold: true`、`@template-scaffold` 和 `@unresolved`。
- 图片、原型图等材料必须先在仓库外经 OCR/AI 转成文本；框架不读取仓库内图片。
- scaffold 位于 generated root，必须经人工评审后复制或发布到 `inputs.bdd_design` 指向的目录，不能直接执行。

### 3.3 生成 OpenAPI 执行资产

```bash
$ATM --config "$CFG" generate
$ATM --config "$CFG" generate --source-id SOURCE --operation-id OPERATION
```

生成 v2 Case/Dataset 时：

- openapi-spec-validator 先验证原始文档。
- operation identity 为 `source_id + operation_id + method + path`；缺失 operationId 时生成稳定 ID。
- 支持本地 `$ref` 和用于生成的保守 `allOf` 合并。
- 外部或循环 `$ref`、无效 JSON Pointer、`oneOf`、`anyOf` 和 `discriminator` 在生成阶段明确失败，不做猜测性降级。
- JSON、form-urlencoded、multipart 分别写入对应请求字段。
- 无显式 `example/default/const/enum` 的被引用请求字段进入 `unresolved_fields`。
- binary multipart 字段不会在项目中生成固定文件。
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
5. 将状态改为 `confirmed`。
6. 填写 `confirmed_by`、ISO `confirmed_at`、`notes`。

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

- CLI 从 wheel 内的 `bdd_framework.behave_support` 安装通用 hooks/steps，不依赖仓库根 `features/`。
- requests.Session 应用连接池、timeout、Retry、TLS、client certificate、proxy 和 trust_env 策略。
- StrictUndefined 在发送请求前阻断缺失模板变量。
- openapi-core 使用原始外置 OpenAPI 对 prepared request 和真实 response 做 operation 级校验。
- 每个 operation 生成独立 `execution_id`；请求构造失败也保留带 `error_stage` 的 Execution 记录。
- 默认不启用 Allure；安装 `autotestmart[reporting]` 后使用 `--allure` 显式生成外置 Allure results，`--no-allure` 用于明确关闭。

### 3.7 报告

```bash
$ATM --config "$CFG" report
```

输出包括：

- `requirement_execution_trace_matrix.csv`
- `binding_candidate_debug_matrix.csv`
- `coverage_summary.md`
- `human_execution_report.md`
- `failed_cases.md`
- `unified_quality_report.md`

Binding 与 Execution 只按完整严格键关联，不使用场景名或 case 名猜测。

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

只处理 manifest 中登记、位于 generated/runtime/report roots 且 `cleanup: true` 的条目。输入、人工 Binding 和标记为 `cleanup: false` 的设计草稿不会被猜测删除。

## 4. 推荐执行顺序

```text
validate → prepare → scaffold（可选）→ 人工评审设计态 Gherkin
→ generate → binding generate → 人工确认 Binding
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
# 人工确认 candidate Binding；Codex 只能推荐，不能代替 confirmed
# Codex 基于明确证据修正 referenced Case/Dataset；测试人员确认后：
$ATM --config "$CFG" ai approve G4 --reviewer '<测试人员>' --note '<数据证据与差异>'
$ATM --config "$CFG" ai pipeline
```

如果启用了数据库写能力，G6 还需要单独人工确认。失败后先执行：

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
| `workspace.root` 与四 root 混用 | 二选一；推荐只保留 `workspace.root` |
| workspace roots 重叠 | 旧兼容配置中拆分四个独立目录 |
| OpenAPI 重复 operationId | 在同一 source 内修正规范；跨 source 使用完整 identity |
| 无 Scenario ID 或 Scope | 修订设计态 Gherkin |
| confirmed 失效 | OpenAPI、设计、候选或 examples 已变化；先重新执行 `ai prepare`，再重新评审 Binding 和测试数据 |
| Case/Dataset identity 不一致 | 重新生成资产并修正 Binding |
| `unresolved_fields` 非空 | 从外部数据或人工评审提供明确值 |
| 请求未发出 | 检查 StrictUndefined、TLS、代理和外部数据 |
| 无 Schemathesis | 在当前外置 Python 环境安装 `autotestmart[contract]`；仓库开发环境可安装 `.[dev]` |

## 6. 入口约束

`autotestmart` Click CLI 是唯一正式入口。仓库不提供 `scripts/` 或根 `features/` 兼容层；正式编排位于包内应用服务，CLI 只承担参数解析、用户输出和退出码转换。
