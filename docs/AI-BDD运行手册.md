# AutoTestMart-v2 运行手册

## 1. 前置条件

- Python 3.11 或更高版本。
- Python 虚拟环境位于项目仓库外。
- 正式配置和 `workspace.root` 位于项目仓库外；一个项目、一个环境、一个需求使用一个 workspace。
- OpenAPI、需求、设计 Feature、数据和凭据不进入仓库。

```bash
python3 -m venv /absolute/path/to/venvs/autotestmart-v2
/absolute/path/to/venvs/autotestmart-v2/bin/python -m pip install --upgrade pip
/absolute/path/to/venvs/autotestmart-v2/bin/python -m pip install -e '.[dev]'
```

`dev` 已包含数据库、Excel、报告和测试依赖。发布 wheel 的默认安装只包含 HTTP/BDD 核心功能；按需安装 `ai`、`database`、`excel`、`reporting` 或 `full` extra。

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
    bdd-design/
    data/
```

推荐配置为：

```yaml
workspace:
  root: /external/autotestmart
  project_name: 商城
  requirement_name: 商品下单
```

框架自动派生 `input`、`generated`、`runtime` 和 `reports`，后三个目录不存在时自动创建。工作区模型严格拒绝其他根目录字段，避免同一项目出现两套物理布局。

测试人员在 `input/requirements/raw` 和 `input/openapi` 放入需求材料、接口文档；同一需求材料目录中的文档、原型图和截图都视为同一个需求。AI 完成需求澄清并经 G2 确认后，再把设计态 Gherkin 写入 `input/bdd-design`，该目录不要求测试人员预先准备业务用例。

复制日常接口测试最小模板：

```bash
cp config/templates/ai-bdd-workspace.yaml /external/autotestmart/ai-bdd.yaml
```

最小模板之外的字段都有面向当前测试环境的默认值。只有使用数据库、外部数据源、代理、严格证书校验、客户端证书或 AI provider 时，才参考 `config/templates/ai-bdd-workspace-full.yaml` 增加对应模块。

统一鉴权 token 可以直接写在仓库外正式配置中：

```yaml
environment:
  name: test
  kind: test
  base_url: https://test.example.com
  headers:
    Authorization: Bearer replace-with-test-token
```

直接填写的 token 会保存在该 YAML 中，因此文件不得提交到框架仓库，并应限制本机读取权限。`${TEST_TOKEN}` 只是可选的环境变量写法，不是强制要求。`environment.variables` 也没有内置 `tenant_id`；只有 Case/Dataset 模板明确引用某个业务变量时才需要配置。

`environment.kind` 只接受 `test`、`release`。模板默认为 `test`；缺少该字段时配置校验会一次性报告，AI 询问环境后补入配置。`release` 表示生产环境，当前版本禁止批准和发起正式请求，不提供强制绕过。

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

新项目优先使用只读前置检查：

```bash
$ATM --config "$CFG" ai preflight --json-output
```

该命令不创建输出目录，也不打印 token 值。它把当前可发现的配置字段、路径、需求材料、OpenAPI、operation 和鉴权缺失一次列出；用户补充后，AI 负责更新外置配置或材料，再重新检查。

### 3.2 生成上游设计脚手架

```bash
$ATM --config "$CFG" scaffold
$ATM --config "$CFG" scaffold /external/autotestmart/input/requirements/raw/requirement.md --name requirement
```

- raw requirement 会生成 clarification、normalized PRD 和 BDD scaffold。
- normalized PRD 输入只生成 BDD scaffold。
- Template provider 只复述输入并生成待填结构，标记 `scaffold: true`、`@template-scaffold` 和 `@unresolved`。
- 支持 `.md`、`.txt`、`.pdf`、`.docx`、`.png`、`.jpg`、`.jpeg` 需求材料。AI 读取时先识别原型图和截图，再用文档补全；发现差异时收集完全部差异，一次交给用户澄清，澄清结果才成为事实。
- PDF、Word、原型图或截图必须形成一份合并后的规范化 Markdown。AI 将正文整理好后调用 `ai record-requirement /absolute/path/to/content.md`，框架写入原材料目录的 `normalized/YYYYMMDD-NN.md`，同日按 `01`、`02` 自增，读取时使用编号最新的一份。
- 规范化文件记录全部原材料的 SHA-256。新增或修改任何材料后旧版本自动过期，必须按“先图后文”重新整理并生成新编号。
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
- request scaffold 遇到外部或循环 `$ref`、无效 JSON Pointer、`oneOf`、`anyOf` 和 `discriminator` 时直接报错，不猜测、不降级。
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

### 3.6 dry-run 与正式执行

正式执行只允许通过 `ai pipeline`。它先编译并执行 Behave `dry-run`，检查 Feature、步骤定义、Binding、Case、Dataset、变量和命令能否组成可运行计划；`dry-run` 不发送 HTTP 请求，也不验证测试数据在真实环境中是否存在或符合业务条件。数据缺失或值错误可能在 compile 阶段被发现，也可能只能在正式请求和业务断言阶段暴露。

- CLI 从 wheel 内的 `bdd_framework.behave_support` 安装通用 hooks/steps，不依赖仓库级运行资产。
- requests.Session 应用连接池、timeout、Retry、TLS、client certificate、proxy 和 trust_env 策略，并在同一正式 run 的 Scenario 间复用；Scenario 参数仍逐场景隔离。
- StrictUndefined 在发送请求前阻断缺失模板变量。
- openapi-core 以外置 OpenAPI 为事实源，对 prepared request 和真实 response 做 operation 级校验；如显式启用兼容规则，则只校验受控转换后的内存副本。
- Spring/Java 兼容默认关闭，不根据 `info.description` 猜测。启用时 Java placeholder 与 nullable 属性分别显式配置，nullable 只接受 `Schema.property` 精确白名单；不会改写原始 OpenAPI。
- 每个 operation 生成独立 `execution_id`；请求构造失败也保留带 `error_stage` 的 Execution 记录。
- 每次正式执行生成独立 `run_id`，Execution summary、Allure results 和质量报告均按 run 隔离；持久化使用同目录临时文件和原子替换。
- Case/Dataset 和静态 YAML/JSON/CSV/Excel 数据源在同一 run 内只校验加载一次；含 `sql_query` 的动态数据源按 Operation 重新读取。OpenAPI index 与每个 source 的运行时 validator 在同一 run 内复用。
- `runtime/runs/<run_id>/performance_summary.yaml` 只在正式 run 开始后记录 pipeline 阶段耗时；Execution 的 `timings_ms` 记录 Operation 内部耗时，字段均为统计元数据。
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

正式执行在 summary 完整存在后更新 `runtime/latest-execution.yaml`；`report` 始终把正式报告写入 `quality_reports/runs/<run_id>/`，六类报告全部完成后才更新 `quality_reports/latest-run.yaml`。缺少 summary，或 summary、项目、需求、环境、run_id 与当前 workspace 不一致时直接失败。

报告分三层：Scenario ID 统计设计覆盖；Scenario Instance 按 Outline example 独立统计且最终状态互斥；Operation 行保留请求、响应、断言和完整 execution identity。Binding 与 Execution 只按完整严格键关联，不使用场景名或 case 名猜测。

### 3.8 清理

```bash
$ATM --config "$CFG" clean --dry-run
$ATM --config "$CFG" clean
```

只处理 manifest 中登记、位于 `<workspace>/generated`、`<workspace>/runtime` 或 `<workspace>/reports` 且 `cleanup: true` 的条目。输入、人工 Binding、设计草稿和正式 run 证据均标记为 `cleanup: false`，不会被普通 clean 误删；审计保留期结束后应按项目批准的归档/删除流程处置。

## 4. AI 编排层正式闭环

新项目可以直接对 AI（Codex 或 Claude Code）说：“使用 `/external/autotestmart/ai-bdd.yaml` 开始这个需求的接口测试。”配置和材料已经齐全时直接进入门禁；未齐全时，AI 根据 `ai preflight` 一次列出缺失项，用户回复后自动补齐其有权修改的配置内容。

当前同时支持 Codex 和 Claude Code 交互。核心协议和执行引擎不依赖特定 AI 专用格式；普通 CLI 不会自行完成需求分析、澄清和人工确认，也不会绕开门禁执行另一条 pipeline。

确定性命令顺序为：

```bash
$ATM --config "$CFG" ai preflight --json-output
$ATM --config "$CFG" ai init --reviewer '<测试人员>'
$ATM --config "$CFG" ai status --json-output
# AI 分析并提问；测试人员明确确认后：
$ATM --config "$CFG" ai approve G1 --reviewer '<测试人员>' --note '<需求确认结论>'
# AI 按 testcase-bdd-sdd Skill 设计用例；测试人员明确确认后：
$ATM --config "$CFG" ai approve G2 --reviewer '<测试人员>' --note '<设计确认结论>'
$ATM --config "$CFG" ai prepare
# 人工填写 candidate Binding；测试人员执行 binding approve，AI 不能代替确认
$ATM --config "$CFG" ai refresh
# 批量数据不足时可先用受控造数生成（可选，见 docs/受控造数使用手册.md）：
$ATM --config "$CFG" data generate
# AI 基于明确证据修正 referenced Case/Dataset；测试人员确认后：
$ATM --config "$CFG" ai approve G4 --reviewer '<测试人员>' --note '<数据证据与差异>'
$ATM --config "$CFG" ai approve-execution --reviewer '<测试人员>' \
  --note '<确认项目、需求、test 环境、场景范围和副作用>'
$ATM --config "$CFG" ai pipeline
```

`ai status` 只读取现有 `state.yaml`。它不会刷新输入哈希或改写状态；尚未初始化时返回受控 CLI 错误。人工修改外置输入、Binding 或数据后使用 `ai refresh`；`ai init`、`ai approve`、`ai prepare`、`ai failure-note` 和 `ai pipeline` 也会显式刷新并原子写入状态。
`ai status --json-output` 中的 `last_refresh_duration_ms` 是最近一次门禁刷新耗时；正式 run 的阶段和 Operation 耗时分别见 `performance_summary.yaml` 与 Execution `timings_ms`。
对于已经通过 G9 的会话，`ai refresh` 会重新校验 `last_run_id` 对应的 Execution summary、`latest-run`、六类 run 隔离报告和内容指纹；证据缺失或被改写会立即阻断 G9。`ai pipeline` 在 G9 blocked 时返回非零退出码，即使 Behave 本身返回 0。

如果存在非只读/未知 HTTP operation、数据库写能力或 database mutation，G6 还需要单独人工确认。每次正式执行都要重新执行 `ai approve-execution`，确认只能使用一次；失败重跑也要重新确认。确认绑定当前需求、OpenAPI、设计、Binding、数据、环境、副作用、`--tags` 和 `--allure`。批准时使用了这些参数，执行时必须原样提供。带 `--tags` 的部分执行不会通过完整闭环 G9。

同一 workspace 的写入型 CLI 同一时间只允许一个任务，活动锁会报告 PID、操作和开始时间，进程消失后的旧锁自动恢复。当前不规划多 workspace 并行，也不提供并发压测；业务场景中“100 个用户同时下单”仍是同一需求、同一 workspace，但当前框架不负责生成这类并发负载。

环境名称、`kind` 或 `base_url` 改变后，G1/G2/G3 保留，G4/G5/G6/G9 和当次执行确认失效。若新环境没有副作用，刷新后 G6 回到 `not_applicable`；否则必须重新授权。

失败后先执行：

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
| workspace 出现未声明字段 | 只保留 `root/project_name/requirement_name` |
| 缺少需求材料 | 当前不支持敏捷接口测试；补充至少一种正式需求材料 |
| 材料路径存在但目录为空 | 修正路径或补充 PRD、需求说明、验收说明、原型图或截图 |
| 规范化需求过期 | 原始图片、PDF、Word 或同目录材料已变化，重新生成 `normalized/YYYYMMDD-NN.md` |
| OpenAPI 重复 operationId | 在同一 source 内修正规范；跨 source 使用完整 identity |
| 无 Scenario ID 或 Scope | 修订设计态 Gherkin |
| confirmed 失效 | OpenAPI、设计、候选或 examples 已变化；先重新执行 `ai prepare`，再重新评审 Binding 和测试数据 |
| Case/Dataset identity 不一致 | 重新生成资产并修正 Binding |
| `unresolved_fields` 非空 | 从外部数据或人工评审提供明确值 |
| 受控造数输入不存在 | `inputs.generated_data` 声明的目录缺失；补齐目录或移除该配置 |
| generated_data 证据来源不可核实 | `source_ref` 不在受控造数目录内或文件不存在；改成真实存在的文件后重新确认 G4 |
| 造数 spec 表名冲突 | 不同 spec 生成了同名表；调整 spec 表名或锚定文件名 |
| 请求未发出 | 检查 StrictUndefined、TLS、代理和外部数据 |
| `environment.kind=release` | 当前版本禁止正式执行，改用已确认的测试环境 |
| 正式执行确认失效 | 资产、环境或执行参数已变化，重新执行 `ai approve-execution` |

## 6. 入口约束

`autotestmart` Click CLI 是唯一机器入口，`autotestmart ai pipeline` 是唯一正式执行入口。正式编排位于包内应用服务，CLI 只承担确定性状态、校验、生成、执行、报告和退出码转换。仓库不提供普通 `run`、普通 `pipeline`、`contract` 或平行业务入口。
