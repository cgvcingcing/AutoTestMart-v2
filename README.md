# AutoTestMart-v2

AutoTestMart-v2 是一个“业务资产全部外置、人工确认 Binding、按 OpenAPI operation 严格追踪”的 API BDD 自动化框架。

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
- 四个 workspace root 必须位于仓库外，互不相同且不能相互嵌套。
- 项目内不得创建 `venv`/`.venv`；Python 环境也必须外置。
- `tests/` 是框架回归测试，不包含固定业务 fixture；测试通过 `tmp_path` 动态创建临时外置工作区。
- 仓库不保留根 `features/` 或 `scripts/`；正式 Behave hooks/steps 随 `bdd_framework` wheel 打包，`autotestmart` Click CLI 是唯一正式入口。

## 技术基线

- Pydantic v2：配置和持久化领域契约。
- openapi-spec-validator：OpenAPI 文档合法性。
- openapi-core：真实请求/响应的 operation 级运行时校验。
- gherkin-official：Rule、Background、DocString、DataTable、Scenario Outline AST。
- requests.Session + urllib3 Retry：连接池、超时、重试、TLS、代理。
- RapidFuzz：可解释的候选 operation 排序。
- Click：统一 CLI。
- Schemathesis：补充式契约测试。
- SQLAlchemy + PyMySQL：读写分离的 MySQL 连接池和绑定参数 SQL。
- SQLGlot + Tenacity：SQL AST 安全门禁、受控 INSERT/UPDATE/DELETE 和最终一致性轮询。
- Template provider / 可选 LiteLLM：生成待人工评审的上游草稿。

Template provider 只生成结构化脚手架，不声称理解需求，也不会绕过人工确认。

## 测试设计 Skill

根目录 `testcase-bdd-sdd-skill/SKILL.md` 是需求证据进入框架完整链路前的正式测试设计入口。它负责选择测试设计方法、生成可评审的设计态 Gherkin，并建立 Requirement 到稳定 Scenario ID 的追溯关系；目录名、frontmatter `name`、scope tags 和 Gherkin 关键字属于机器协议，不随中文说明变化。

Skill 到框架的交接边界为：

```text
需求证据 → Skill 生成并评审设计态 Gherkin → candidate Binding → 人工确认 Binding → 编译与执行
```

## 安装

```bash
python3 -m venv /absolute/path/to/venvs/autotestmart-v2
/absolute/path/to/venvs/autotestmart-v2/bin/python -m pip install --upgrade pip
/absolute/path/to/venvs/autotestmart-v2/bin/python -m pip install -e '.[dev]'
```

`dev` 用于本仓库开发与完整回归。发布 wheel 的默认安装只包含 HTTP/BDD 核心能力；按实际用途选择 `ai`、`contract`、`database`、`excel`、`reporting` 或 `full` extra，避免把非必需运行时装入核心环境。

需要执行数据库查询、断言或受控数据准备/清理时，安装数据库扩展；需要运行 MySQL 容器集成测试时，再安装测试扩展：

```bash
/absolute/path/to/venvs/autotestmart-v2/bin/python -m pip install -e '.[test,database]'
/absolute/path/to/venvs/autotestmart-v2/bin/python -m pip install -e '.[test,database,test-database]'
```

生产安装可从构建出的 wheel 安装。依赖事实源是 `pyproject.toml`；`requirements.lock` 由 pip-tools 针对 `dev` extra 生成，不包含单独按需安装的 `ai` extra。

## 配置

将通用配置模板复制到仓库外，再按环境修改：

```bash
cp config/templates/ai-bdd-workspace.yaml /absolute/path/to/workspace/ai-bdd.yaml
export TEST_TOKEN='replace-me'
export TEST_TENANT_ID='replace-me'
```

配置版本为 `2.0`；完整约束见 `config/schema/ai-bdd-workspace.schema.json`。

## 权威 CLI

以下示例省略重复前缀：

```bash
ATM=/absolute/path/to/venvs/autotestmart-v2/bin/autotestmart
CFG=/absolute/path/to/workspace/ai-bdd.yaml
```

```bash
$ATM --config "$CFG" validate
$ATM --config "$CFG" prepare
$ATM --config "$CFG" scaffold
$ATM --config "$CFG" generate
$ATM --config "$CFG" binding generate
# 人工核对并确认外置 Binding
$ATM --config "$CFG" binding validate
$ATM --config "$CFG" compile
$ATM --config "$CFG" run
$ATM --config "$CFG" report
$ATM --config "$CFG" contract
$ATM --config "$CFG" clean --dry-run
$ATM --config "$CFG" pipeline
```

`generate` 只生成 Case/Dataset，不生成 Feature；`scaffold` 生成待评审需求/BDD 草稿。可执行 Feature 只能由 `compile` 根据 confirmed Binding 生成。

## 核心门禁

- Scenario ID 在所有设计输入中全局唯一。
- 每个场景必须且只能属于 `api`、`api_indirect`、`e2e_pending`、`unresolved` 之一。
- 候选匹配永远不会自动变成 `confirmed`。
- confirmed Binding 必须包含完整 operation identity、operations、reviewer、ISO 时间和说明。
- Case、Dataset 和 Binding 的 operation identity 必须完全一致；Dataset 还必须属于指定 Case。
- 无显式 example/default/const/enum 的请求字段进入 `unresolved_fields`，不会伪造可执行数据。
- Case 不嵌入响应 Schema；运行时从外置原始 OpenAPI 读取并由 openapi-core 校验。
- 所有持久化执行证据在写入前递归脱敏。

详细操作见 `docs/AI-BDD运行手册.md`，协议见 `docs/AI-BDD通用步骤协议.md`，数据库接入见 `docs/数据库读写与数据源使用手册.md`。
