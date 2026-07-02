# AI 驱动 BDD 接口自动化项目详细改造路线图

## 1. 项目定位

本项目当前定位是一个基于 behave 的 AI-BDD + OpenAPI 接口自动化低代码框架。主线不内置业务示例资产，真实业务接入时只需要补充需求材料、OpenAPI、feature、case、dataset 和环境配置。

核心目标不是让 AI 每次生成临时 Python 代码，而是建设一套稳定的通用执行能力，让 AI 或人工只生成结构化产物：

- 待澄清需求点
- 范式 PRD
- BDD/Gherkin feature 文件
- OpenAPI 文档
- 接口用例 YAML
- 参数化数据 YAML
- 覆盖报告输入数据

最终链路：

```text
需求原型 / 截图 / 方案 docs
  -> AI 输出待澄清需求点
  -> 人工确认或补充
  -> AI 转换范式 PRD
  -> AI 基于 testcase-bdd-sdd-skill 生成 BDD/Gherkin 用例
  -> 框架读取 OpenAPI 文档并建立 operation 索引
  -> 生成场景-接口追踪矩阵
  -> 基于 OpenAPI schema 和业务数据生成参数化测试数据
  -> behave 执行通用步骤库
  -> Allure 输出执行证据
  -> 生成质量覆盖报告和统一质量报告
```

关键原则：

- AI 生成的 `.feature` 文件必须使用固定步骤模板，不能随意发明步骤。
- 新增业务场景时，原则上不新增 Python step 代码。
- BDD 用例和 OpenAPI 接口必须双向关联，不能各自孤立。
- 接口执行、参数化、OpenAPI 解析、契约测试优先使用成熟库。
- 自研部分只做必要胶水层、追踪矩阵、配置约定和报告聚合。

## 2. 当前主线能力

| 能力 | 当前实现 | 状态 |
| --- | --- | --- |
| behave BDD 执行骨架 | `features/`、`features/steps/api_steps.py`、`features/environment.py` | 已完成 |
| 通用步骤协议 | `docs/AI-BDD通用步骤协议.md` | 已完成 |
| 低代码接口用例 | `test_data/cases/` YAML case | 已完成 |
| 参数化数据 | `test_data/datasets/` YAML dataset | 已完成 |
| 外置数据源 | `real.yaml` 配置 `data_sources`，支持 YAML/JSON 文件、目录和 SQL 导出 JSON | 已完成 |
| 参数映射层 | 支持 entities、aliases、operation_mappings 解析为最终 dataset | 已完成 |
| 环境配置 | `test_data/env/real.yaml` 统一管理 base_url 和 headers | 已完成 |
| 真实 HTTP 执行 | case 统一走真实 HTTP，请求参数由 env、dataset、运行期参数渲染 | 已完成 |
| JSONPath 提取 | `bdd_framework/extractor.py` | 已完成 |
| 状态码和字段断言 | `bdd_framework/assertion.py` | 已完成 |
| OpenAPI 文档读取 | `bdd_framework/openapi_index.py` | 已完成 |
| OpenAPI operation 索引 | 支持 path、method、operationId、tags、summary、description | 已完成 |
| OpenAPI 自动生成 | `scripts/generate_openapi_artifacts.py` 生成 feature/case/dataset | 已完成 |
| OpenAPI 数据生成 | `scripts/generate_openapi_datasets.py` | 已完成 |
| 响应 schema 递归校验 | 支持 `$ref`、`allOf`、object、array、required、基础类型 | 已完成 |
| Allure 集成 | behave 执行时输出 `reports/allure-results`，可生成 HTML | 已完成 |
| 质量覆盖报告 | `scripts/generate_quality_report.py` | 基础完成，原因聚合持续增强 |
| 统一质量报告 | `scripts/generate_unified_quality_report.py` | 已完成 |
| Schemathesis 入口 | `scripts/run_schemathesis_contract.py` | 已提供入口 |
| AI 产物生成入口 | `bdd_framework/ai_pipeline.py` 当前为模板化可插拔实现 | 已提供入口 |
| AI-BDD 生成产物清理 | `scripts/clean_ai_bdd_artifacts.py`，旧 `clean_runtime_outputs.py` 兼容转调 | 已完成 |

## 3. 技术栈

| 分层 | 选型 | 用途 |
| --- | --- | --- |
| BDD 执行 | behave | Given/When/Then 场景表达和执行 |
| HTTP 请求 | requests | 真实接口调用 |
| 参数化 | behave Scenario Outline + YAML | 可读、低代码、便于 AI 和人工审查 |
| 数据模板 | Jinja2 | request body/header/path 变量渲染 |
| YAML | PyYAML | case、dataset、env 配置读取 |
| JSONPath | jsonpath-ng | 响应字段提取 |
| JSON Schema | jsonschema + 自研递归校验 | 响应结构校验和 OpenAPI schema 校验 |
| OpenAPI 校验 | openapi-spec-validator | OpenAPI 文档基础校验 |
| 契约测试 | Schemathesis | 真实服务可访问后的契约和边界测试 |
| 报告 | allure-behave | behave 执行证据和附件 |

## 4. 当前目录结构

```text
AutoTestMart-v2/
├── ai_assets/                     # AI 辅助资产入口
├── api_specs/
│   ├── README.md
│   └── openapi/                   # 真实业务 OpenAPI 文档
├── bdd_framework/                 # behave 胶水层和通用执行能力
├── docs/                          # 项目文档、运行手册、路线图
├── docs_prd/
│   ├── raw/                       # 原始需求材料
│   ├── clarification/             # 澄清问题输出
│   └── normalized_prd/            # 范式 PRD
├── features/
│   ├── generated/                 # AI/人工生成的可执行 feature
│   ├── generated_openapi/         # OpenAPI 自动生成的 feature
│   ├── steps/                     # 固定通用 step 库
│   └── environment.py             # behave 生命周期上下文
├── reports/
│   └── quality_coverage/          # 质量覆盖报告
├── scripts/                       # 生成、执行、清理、报告脚本
├── test_data/
│   ├── cases/                     # 接口用例 YAML
│   ├── datasets/                  # 参数化数据集
│   ├── env/                       # 真实环境配置
│   ├── external_sources/          # 本地示例外置数据源，可替换为项目外路径
│   └── params/                    # 运行期提取参数
├── testcase-bdd-sdd-skill/        # BDD 用例生成方法论
├── requirements-bdd.txt
└── 需求描述文档模板.md
```

## 5. 核心链路设计

### 5.1 需求到 PRD

输入：

- 需求原型
- 需求截图
- 方案文档
- 口头描述整理

输出：

- 待澄清问题清单
- 范式 PRD
- 风险、假设、冲突点
- 缺失字段、缺失接口、缺失数据源

当前状态：

- `docs_prd/raw/`、`docs_prd/clarification/`、`docs_prd/normalized_prd/` 已作为入口保留。
- `bdd_framework/ai_pipeline.py` 提供模板化可插拔生成函数。
- 尚未绑定真实大模型服务。

### 5.2 PRD 到 BDD

输入：

- 范式 PRD
- `testcase-bdd-sdd-skill/`
- `docs/AI-BDD通用步骤协议.md`

输出：

- `features/generated/*.feature`

约束：

- 只能使用已登记通用步骤。
- 业务差异进入 case、dataset、OpenAPI 映射，不新增业务专用 step。
- 每个场景应能关联需求、接口、数据和断言。

### 5.3 OpenAPI 到可执行产物

输入：

- `api_specs/openapi/*.yaml`
- `api_specs/openapi/*.yml`
- `api_specs/openapi/*.json`

输出：

- `features/generated_openapi/*.feature`
- `test_data/cases/openapi_*_cases.yaml`
- `test_data/datasets/openapi_*_datasets.yaml`

命令：

```bash
venv/bin/python scripts/generate_openapi_artifacts.py
```

当前能力：

- 读取并校验 OpenAPI 文档。
- 建立 operation 索引。
- 从 query/header/path/body schema 生成请求模板。
- 生成正向、空值、缺失等基础数据集，并补充 title、purpose、coverage、input_summary、expected_result 等人类语义字段。
- 自动生成的 Examples 保留执行前可知字段：case_id、title、dataset_id、input_summary、expected_result、coverage、status_code。
- 自动生成真实 HTTP 用例。

如果 `test_data/env/real.yaml` 配置了 `artifact_paths.output.root`，上述 feature/case/dataset 会输出到外置目录；项目内目录是未配置外置输出时的 fallback。

### 5.4 执行与断言

执行入口：

```bash
venv/bin/python scripts/run_ai_bdd_pipeline.py
```

执行过程：

- 有 OpenAPI 文档时自动生成数据和产物。
- 有 feature 时执行 behave。
- case 统一走真实 HTTP 请求。
- `base_url` 和通用鉴权头统一读取 `test_data/env/real.yaml`。
- `real.yaml` 可配置外置数据源，运行时优先解析外部 dataset，项目内 dataset 作为兜底。
- 外置数据源可通过 entities、aliases、operation_mappings 将业务实体实例映射成接口参数。
- 支持状态码断言、JSONPath 字段断言和 OpenAPI schema 递归断言。

### 5.5 外置数据源与参数映射

第一阶段目标：

- 支持外置 `yaml`、`yaml_dir`、`json`、`json_dir`。
- 支持 `json_sql_export` 读取 SQL 查询导出的 JSON。
- 支持项目内 `test_data/datasets/` 作为兜底。
- 保护 `base_url`、`headers`、`cookies`、`auth`，避免 dataset 覆盖环境配置。

第二阶段目标：

- 支持 `entities` 维护业务对象多实例。
- 支持 `aliases` 维护接口字段名到标准业务字段的映射。
- 支持 `operation_mappings` 将业务实体字段解析为最终接口参数。
- 支持 `dataset_templates` 从列式/表格式数据源自动展开多组 dataset。

第三阶段目标：

- 支持 CSV/Excel 数据源，提升业务测试数据维护便利性。
- 支持数据库查询型数据源，面向测试环境动态数据准备和校验。

### 5.6 报告与质量覆盖

输出：

- `reports/allure-results/`
- `reports/allure-report/`
- `reports/quality_coverage/scenario_api_trace_matrix.csv`
- `reports/quality_coverage/matcher_debug_matrix.csv`
- `reports/quality_coverage/coverage_summary.md`
- `reports/quality_coverage/human_execution_report.md`
- `reports/quality_coverage/failed_cases.md`
- `reports/quality_coverage/unified_quality_report.md`

质量覆盖关注：

- BDD 场景覆盖情况
- OpenAPI operation 覆盖情况
- 场景与接口匹配置信度
- 最终场景执行状态
- failed 原因聚合
- blocked/skipped 原因持续增强

报告中承载执行后字段：actual_result、assertion_result、failure_root_cause。Examples 不承载这些执行后结果。

## 6. 分阶段路线

### 阶段 0：项目目标与主线边界确认

目标：

- 明确 AI-BDD/OpenAPI 是当前唯一主线。
- 明确项目不内置业务示例资产。
- 明确真实业务资料的入口目录。

状态：已完成。

### 阶段 1：文档体系与进度管控体系

目标：

- 建立路线图、运行手册、通用步骤协议、任务管控表。
- 每次阶段推进后同步更新文档。

状态：已完成。

### 阶段 2：behave 骨架与通用步骤协议

目标：

- 建立可持续的 BDD 运行结构。
- 定义 AI 可生成步骤模板。

状态：已完成。

### 阶段 3：接口用例数据规范与参数化规范

目标：

- 建立低代码接口用例格式。
- 建立数据集、环境配置和运行参数规范。

状态：已完成。

### 阶段 3A：外置数据源与参数映射第一阶段

目标：

- 支持 `real.yaml` 配置项目外或项目内外置数据源。
- 支持 YAML/JSON 文件和目录。
- 外置数据源中的直接 `datasets` 可参与执行。

状态：已完成。

### 阶段 3B：外置数据源与参数映射第二阶段

目标：

- 建立 `entities`、`aliases`、`operation_mappings`。
- 解决不同接口字段名指向同一业务值的问题。
- 解决同一业务字段存在多个业务对象实例的问题。

状态：已完成基础闭环。

### 阶段 3C：外置数据源与参数映射第三阶段

目标：

- 支持 CSV/Excel 数据源。
- 支持数据库查询型数据源。
- 目的在于支持多样化测试数据来源。

状态：CSV/Excel 已完成；数据库查询型数据源未开始。

### 阶段 4：OpenAPI 读取与接口匹配

目标：

- 让 OpenAPI 和 BDD 用例相辅相成。
- 输出可审查的匹配理由和置信度。

状态：已完成规则化能力，AI 语义匹配待增强。

### 阶段 5：OpenAPI 契约、边界和异常测试

目标：

- 使用 Schemathesis 补充真实服务契约测试。
- 将契约测试结果并入质量报告。

状态：已提供入口；真实服务执行和结果汇总待接入。

### 阶段 6：Allure 报告和质量覆盖报告

目标：

- 不只看通过失败，还能看覆盖质量。
- 输出请求/响应证据、覆盖情况和阻塞原因。

状态：基础报告已完成；最终场景状态和 failed 原因聚合已接入，blocked/skipped 原因待继续增强。

### 阶段 7：AI 全链路流水线

目标：

- 将需求材料、澄清、PRD、BDD、OpenAPI、执行和报告串成可持续流程。

状态：模板化入口已完成；真实大模型服务待接入。

### 阶段 8：主线收敛与资产清理

目标：

- 移除旧资产、示例资产、专项示例脚本和过期文档口径。
- 保持项目面貌干净，避免误以为内置业务资产仍可运行。

状态：已完成。

### 阶段 9：真实业务接入准备

目标：

- 保留空业务入口目录。
- 确保无真实 OpenAPI/feature 时脚本友好退出。
- 等待真实业务资料落地后验证端到端链路。

状态：已完成。

## 7. 当前限制

- 当前主线没有内置业务示例，需先放入真实 OpenAPI、feature、case 或 dataset。
- 真实接口执行需要真实 base_url、账号、密码、鉴权规则。
- 外置数据源当前支持 YAML/JSON、SQL 导出 JSON、CSV/Excel；数据库查询型数据源待实现。
- OpenAPI 匹配当前是规则化可审查匹配，后续可接入 AI 语义匹配增强。
- Schemathesis 已安装并提供入口，真实契约测试需要真实服务 base_url。
- Schemathesis 执行结果尚未统一并入质量覆盖报告。
- AI 产物生成当前为模板化可插拔实现，尚未绑定真实大模型服务。
- failed 原因聚合已输出到 `failed_cases.md`；blocked/skipped 原因聚合仍需增强。

## 8. 下一步建议

| 优先级 | 下一步 | 目标 |
| --- | --- | --- |
| P0 | 接入真实业务 OpenAPI | 验证 OpenAPI 索引、生成、匹配和 schema 校验 |
| P0 | 接入真实业务环境和测试数据 | 验证真实 HTTP 执行链路 |
| P1 | 基于真实 PRD 生成 BDD feature | 验证需求到执行闭环 |
| P1 | 汇总 Schemathesis 契约测试结果 | 让契约测试进入质量报告 |
| P1 | 增强 blocked/skipped 原因聚合 | 让报告具备更完整的问题定位能力 |
| P2 | 接入 AI 语义匹配和生成服务 | 提升场景-接口匹配和产物生成质量 |

## 9. 执行原则

- 每次只推进一个阶段或一个小任务。
- 每个任务必须有输入、输出和验收标准。
- 文档、feature、数据、代码变更分开审查。
- 所有 AI 推断必须可追溯、可确认。
- failed 和 blocked 不能算 passed。
- 优先用真实业务跑通一条完整闭环，再横向扩展更多业务。
