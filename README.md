# AutoTestMart-v2

## 新版产品方向

2026-09-30 已确认按轻型 Test/QA Agent 重做：通过 Claude Code、Codex、ZCode 等交互端接收任务，支持需求审阅、测试设计、意图式造数、接口执行、失败分析和报告。一个需求内可以组合多个任务，结果按轮交付，用户批注后继续修订；缺少资料的任务不阻塞无依赖的其他任务。

产品约定与实施顺序见 [轻型 QA Agent 产品约定与实施计划](docs/轻型QA-Agent产品约定与实施计划.md)。目前新版已实现资料读取、单需求记录、任务依赖与跳过、分轮结果发布和整份批注回读；真实接口执行、需求知识库和意图式批量造数仍未实现。

2026-11-17 起：

- HTML 内嵌图片（含 doc-to-html 生成的 base64 图片）自动导出，正文中标出位置；大图自动生成缩略图和切块，`qa-agent visuals` 列出要看的文件。带图片的资料，草稿必须声明逐张阅读后才能提交。HTML 只读取 `article`/`main` 正文，跳过侧栏目录和页脚。
- 接口资料支持 Charles 导出的 HAR（`.har`）和 JSON Session（`.chlsj`）：整理成脱敏的接口清单，只读取、不重放。
- 测试设计草稿提交时自动检查 Gherkin 语法、`@SCN-*` 唯一性、范围标签和接口细节泄漏，并把场景统计写进任务结果；`qa-agent check-gherkin <file>` 可提前自查。
- 用户只做两次确认：批注待确认问题（已实现）；确认执行计划（后续 R4，以抓包为请求模板）。

新版从 [qa-agent/SKILL.md](qa-agent/SKILL.md) 开始。用户在仓库外提供资料路径与本次目标，Agent 负责内部命令和草稿。三个路径字段的示例见 `config/templates/qa-agent.paths.example.yaml`，可由新版 `qa-agent` 使用；旧 `autotestmart` CLI 不读取它。

安装 `python3 -m pip install -e '.[documents,excel]'` 后可使用 `qa-agent`（documents 扩展包含大图切块所需的 Pillow）。未安装命令时，可从框架仓库运行 `python3 -m bdd_framework.qa.cli`。结果默认写入当前用户的 Downloads；业务资料和记录放在外置项目中。Codex 与 Claude Code 已补充 Skill 发现元数据；ZCode 可读取同一份 Skill 并调用 CLI，三个交互端的实际使用仍需分别验证。

## 现有 v2 实现（已冻结）

> 2026-11-17 起冻结：v2 依赖标准 OpenAPI，而实际工作中接口资料主要来自 Charles 抓包。v2 代码和文档保留、测试继续运行，但不再扩展，也不作为默认路线推荐。后续执行能力在新版 qa-agent 中以抓包为输入实现；v2 的脱敏、HTTP 执行和报告组件在复用前逐个用测试确认。

AutoTestMart-v2 是一套由 AI 交互驱动、人工确认关键事实、按 OpenAPI operation 严格追踪的 API BDD 自动化框架。支持 Codex 与 Claude Code 作为交互 AI；门禁状态、资产契约、编译、执行和报告属于独立核心，不写死具体交互 AI，可按需切换。

## 架构

```text
逻辑层
  Requirement / Rule / Scenario / Scope / Assertion intent
        ↓
物理资产层（全部位于仓库外）
  OpenAPI ───────────────→ Case / Dataset
     └→ operation index ─┐
  Design Gherkin ────────┴→ candidate Binding → confirmed Binding
  confirmed Binding + Case / Dataset → Executable Feature
        ↓
执行层
  Behave → requests → openapi-core → Execution → Report / Allure
```

权威追踪链为：

```text
scenario_id
  → operation_sequence
  → source_id + operation_id + method + path
  → case_id
  → dataset_id
  → execution_id
```

不使用场景名、case 标题或单独的 operationId 做模糊关联。

## 仓库边界

- 仓库只保存框架代码、配置模型与 Schema、通用规则、文档和框架测试。
- 原始需求、图片、规范化 PRD、设计 Feature、OpenAPI、Binding、Case、Dataset、可执行 Feature、凭据、运行数据、Allure 和质量报告全部外置。
- 配置只接受一个仓库外 `workspace.root`，框架固定派生 `input/generated/runtime/reports`，不存在第二套目录配置模式。
- `generated/runtime/reports` 在加载正式配置时自动创建；测试人员只需提供 `input` 中的需求材料和 OpenAPI，AI 在 G2 人工确认后将设计态 Gherkin 写入 `input/bdd-design`。
- 项目内不得创建 `venv`/`.venv`；Python 环境也必须外置。
- `tests/` 是框架回归测试，不包含固定业务 fixture；测试通过 `tmp_path` 动态创建临时外置工作区。
- 正式 Behave hooks/steps 随 `bdd_framework` wheel 打包，`autotestmart` Click CLI 是唯一正式入口，仓库不保留平行入口。

## 技术基线

- Pydantic v2：配置和持久化领域契约。
- openapi-spec-validator：OpenAPI 文档合法性。
- openapi-core：真实请求/响应的 operation 级运行时校验。
- gherkin-official：Rule、Background、DocString、DataTable、Scenario Outline AST。
- requests.Session + urllib3 Retry：连接池、超时、重试、TLS、代理。
- RapidFuzz：可解释的候选 operation 排序。
- Click：统一 CLI。
- SQLAlchemy + PyMySQL：MySQL 连接池、JDBC 实例地址转换和绑定参数 SQL。
- SQLGlot + Tenacity：跨库表 SQL AST 权限门禁、受控 INSERT/UPDATE/DELETE 和最终一致性轮询。
- AI 草稿适配接口：保留可替换边界；正式闭环由交互 AI（Codex 或 Claude Code）负责需求理解、提问、设计建议和失败分析。

Template provider 只生成结构化脚手架，不声称理解需求，也不会绕过人工确认。

## 测试设计 Skill

根目录 `testcase-bdd-sdd-skill/SKILL.md` 是需求证据进入框架完整链路前的正式测试设计入口。它负责选择测试设计方法、生成可评审的设计态 Gherkin，并建立 Requirement 到稳定 Scenario ID 的追溯关系；目录名、frontmatter `name`、scope tags 和 Gherkin 关键字属于机器协议，不随中文说明变化。

Skill 到框架的交接边界为：

```text
需求证据 → Skill 生成并评审设计态 Gherkin → candidate Binding → 人工确认 Binding → 编译与执行
```

根目录 `autotestmart-ai-orchestrator/SKILL.md` 是全链路编排入口，同时支持 Codex（`agents/openai.yaml`）和 Claude Code（`agents/claude.yaml`）。项目 `AGENTS.md` 面向 Codex 路由；`CLAUDE.md` 面向 Claude Code 路由。本机可将两份 Skill 链接到 `~/.codex/skills/` 以供 Codex 自动发现。

## 安装

```bash
python3 -m venv /absolute/path/to/venvs/autotestmart-v2
/absolute/path/to/venvs/autotestmart-v2/bin/python -m pip install --upgrade pip
/absolute/path/to/venvs/autotestmart-v2/bin/python -m pip install -e '.[dev]'
```

`dev` 用于本仓库开发与完整回归。发布 wheel 的默认安装只包含 HTTP/BDD 核心能力；按实际用途选择 `ai`、`database`、`excel`、`reporting` 或 `full` extra，避免把非必需运行时装入核心环境。`ai` extra 只保留适配能力，不代表已正式支持其他 AI 宿主。

需要执行数据库查询、断言或受控数据准备/清理时，安装数据库扩展；需要运行 MySQL 容器集成测试时，再安装测试扩展：

```bash
/absolute/path/to/venvs/autotestmart-v2/bin/python -m pip install -e '.[test,database]'
/absolute/path/to/venvs/autotestmart-v2/bin/python -m pip install -e '.[test,database,test-database]'
```

生产安装可从构建出的 wheel 安装。依赖以 `pyproject.toml` 为准；`requirements.lock` 由 pip-tools 针对 `dev` extra 生成，不包含单独按需安装的 `ai` extra。
当前 GitLab CI workflow 已整体停用；合并或推送不会创建 Pipeline。恢复自动校验前必须先经过项目授权，并保持 `requirements.lock` 与 `pyproject.toml` 一致。

## 配置

日常接口测试复制最小配置模板到仓库外，再按环境修改：

```bash
cp config/templates/ai-bdd-workspace.yaml /absolute/path/to/workspace/ai-bdd.yaml
```

最小模板只要求 workspace、输入和真实 `environment.base_url`。统一鉴权 token 可以直接写入仓库外正式配置的 `environment.headers.Authorization`；框架没有内置 `tenant_id`。数据库、外部数据源、代理、自签名 CA、客户端证书或 AI provider 等可选配置见 `config/templates/ai-bdd-workspace-full.yaml`。

当前框架仅面向测试环境，HTTPS 证书校验默认关闭，普通测试人员无需配置 TLS；如需恢复严格证书校验，必须在高级配置中显式设置 `transport.tls.verify: true`，或提供受信任 CA。

配置版本为 `2.0`；完整约束见 `config/schema/ai-bdd-workspace.schema.json`。

正式闭环配置必须声明项目、需求、OpenAPI、需求材料和环境：

```yaml
version: "2.0"
workspace:
  root: /absolute/path/to/autotestmart-workspace
  project_name: 商城
  requirement_name: 商品下单
inputs:
  openapi: [openapi]
  raw_requirements: [requirements/raw]
  bdd_design: [bdd-design]
environment:
  name: test
  kind: test
  base_url: https://test.example.com
```

框架从该目录自动派生 `input`、`generated`、`runtime` 和 `reports`；其他 workspace 路径字段会被严格拒绝。`kind` 只接受 `test` 或 `release`，默认模板使用 `test`；当前版本对 `release` 一律禁止正式 HTTP 执行，也没有强制绕过参数。

## 权威 CLI

以下示例省略重复前缀：

```bash
ATM=/absolute/path/to/venvs/autotestmart-v2/bin/autotestmart
CFG=/absolute/path/to/workspace/ai-bdd.yaml
```

正式执行只有 `ai pipeline` 一个入口。`validate`、`generate`、`data`、`binding`、`compile`、`report` 和 `clean` 是 AI 编排层在闭环中调用的确定性工具，不构成另一条普通 pipeline。

在 AI 编排层（Codex 或 Claude Code）中可以直接说：“使用 `/absolute/path/to/workspace/ai-bdd.yaml` 开始这个需求的接口测试。”AI 先执行只读前置检查，将当前可发现的缺失项一次列完；用户补充后，由 AI 更新外置配置或材料并重新检查。

对应的受门禁命令为：

```bash
$ATM --config "$CFG" ai preflight --json-output
$ATM --config "$CFG" ai init --reviewer tester
$ATM --config "$CFG" ai status --json-output
$ATM --config "$CFG" ai refresh  # 外置输入、Binding 或数据被人工修改后显式刷新
$ATM --config "$CFG" ai approve G1 --reviewer tester --note '需求澄清完成'
$ATM --config "$CFG" ai approve G2 --reviewer tester --note '测试设计已评审'
$ATM --config "$CFG" ai prepare
# 人工填写 Binding 后执行 binding approve；基于结构化 evidence 修正测试数据
# 批量数据不足时先用受控造数生成（可选，见 docs/受控造数使用手册.md）：
$ATM --config "$CFG" data generate
$ATM --config "$CFG" ai approve G4 --reviewer tester --note '测试数据证据已核对'
$ATM --config "$CFG" ai approve-execution --reviewer tester --note '确认在 test 环境执行当前全部场景'
$ATM --config "$CFG" ai pipeline
```

`ai status` 是严格只读命令：不刷新门禁、不更新 `updated_at`、不创建目录，也不要求展开与状态读取无关的 secret 环境变量。外置输入、Binding 或数据被人工修改后使用 `ai refresh` 显式刷新；其他变更命令也会在自己的事务内刷新并原子持久化。
状态中的 `last_refresh_duration_ms` 记录最近一次重新计算门禁所花的时间，可与 run 级 `performance_summary.yaml` 一起定位慢阶段。
已通过 G9 的会话在 `ai refresh` 时还会重新校验当前 `last_run_id` 的 Execution summary、`latest-run` 和六类报告及其内容指纹；证据缺失或被修改会使 G9 转为 blocked。`ai pipeline` 只有在 Behave 与 G9 均成功时才返回零退出码。

每次正式执行都需要新的 `ai approve-execution`，失败后的重跑也不复用旧确认。确认与当前需求、OpenAPI、设计、Binding、数据、环境、副作用、`--tags` 和 `--allure` 绑定，使用一次即失效。失败重试前还必须用 `ai failure-note` 记录根因、受控修改和证据。`ai pipeline` 不会重新生成并覆盖已经人工评审的数据。

`generate` 只生成 Case/Dataset，不生成 Feature；`scaffold` 生成待评审需求/BDD 草稿。可执行 Feature 只能由 `compile` 根据 confirmed Binding 生成。

## 核心门禁

- 每个设计 Scenario 必须且只能有一个 `@SCN-*`，至少有一个 `@REQ-*`；Scenario ID 在全部设计输入中全局唯一。
- 每个场景必须且只能属于 `api`、`api_indirect`、`e2e_pending`、`unresolved` 之一。
- 候选匹配永远不会自动变成 `confirmed`。
- confirmed Binding 必须包含完整 operation identity、operation effect、operations、reviewer、ISO 时间、说明和匹配当前内容的 `reviewed_fingerprint`。
- Case、Dataset 和 Binding 的 operation identity 必须完全一致；Dataset 还必须属于指定 Case。
- 无显式 example/default/const/enum 的请求字段进入 `unresolved_fields`，不会伪造可执行数据；批量数据用 `data generate` 受控生成，靠 `generated_data` 证据引用，仍需 G4 人工确认。
- Case 不嵌入响应 Schema；运行时从外置原始 OpenAPI 读取并由 openapi-core 校验。
- Spring/Java 兼容默认关闭；启用时只转换运行时副本，nullable 仅接受 `Schema.property` 精确白名单，不按描述文本猜测。
- 所有持久化执行证据在写入前递归脱敏。
- 同一 workspace 同一时间只允许一个写入型 AI 编排任务；过期进程锁会自动恢复。这里限制的是编排任务，不是单次测试中的并发用户数；当前版本不提供并发压测能力。
- 环境名称、`kind` 或 `base_url` 变化后，G1/G2/G3 保留，G4/G5/G6/G9 和当次执行确认失效；无副作用时 G6 刷新为 `not_applicable`。
- 每次正式执行生成独立 `run_id`；`latest-execution.yaml` 指向最新 Execution，完整报告生成后 `latest-run.yaml` 才指向对应 run。
- 正式 run 内复用已校验的 Case/Dataset、静态外部数据、OpenAPI operation index/validator 和 HTTP Session；`sql_query` 数据源仍按 Operation 动态读取，以免缓存到过期的数据库查询结果。
- `runtime/runs/<run_id>/performance_summary.yaml` 记录预检、资产生成、编译、dry-run、执行和报告阶段耗时；每条 Execution 记录 Case/Dataset 加载、请求构造、HTTP、响应解析和 OpenAPI 校验耗时，不保存业务值。
- G6 同时覆盖非只读 HTTP operation 与数据库 mutation；G9 要求全部 confirmed API Scenario Instance 具备互斥 passed 终态和完整 run 隔离报告。
- `security.redaction.include_response_body` 控制是否持久化响应体；脱敏后超出 `max_response_body_bytes` 时只保留大小和 SHA-256，二进制响应只保留元数据。

详细操作见 `docs/AI-BDD运行手册.md`，协议见 `docs/AI-BDD通用步骤协议.md`，数据库接入见 `docs/数据库读写与数据源使用手册.md`。
