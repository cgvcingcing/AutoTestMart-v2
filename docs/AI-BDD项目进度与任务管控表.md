# AI-BDD 项目进度与任务管控表

## 1. 项目总览

| 项目项 | 内容 |
| --- | --- |
| 项目名称 | AutoTestMart-v2 AI 驱动 BDD 接口自动化 |
| 当前目标 | 建设需求 -> PRD -> BDD -> OpenAPI -> 接口执行 -> 报告的自动化链路 |
| 主框架 | behave |
| 执行策略 | 当前主线聚焦 AI-BDD/OpenAPI，不内置业务示例资产 |
| 当前阶段 | 阶段 9：干净主线与真实业务接入准备 |
| 当前总体进度 | 98% |
| 当前状态 | 通用框架能力已完成，示例资产和旧资产已移除，主线等待真实业务资料接入 |

状态说明：

| 状态 | 含义 |
| --- | --- |
| 未开始 | 尚未进入执行 |
| 进行中 | 正在执行 |
| 已完成 | 已产出并通过验收 |
| 阻塞 | 缺材料、环境、接口、数据、确认信息 |
| 暂缓 | 有价值但不进入当前阶段 |

## 2. 阶段进度总表

| 阶段 | 阶段名称 | 目标 | 状态 | 进度 | 主要交付物 |
| --- | --- | --- | --- | --- | --- |
| 0 | 项目目标与主线边界确认 | 明确 AI-BDD/OpenAPI 主线能力边界 | 已完成 | 100% | 改造目标、主线目录约定 |
| 1 | 文档体系与进度管控体系 | 建立路线图和任务管控 | 已完成 | 100% | 路线图、管控表 |
| 2 | behave 骨架与通用步骤协议 | 建立可执行 BDD 基础结构 | 已完成 | 100% | `features/`、`environment.py`、通用 step |
| 3 | 接口用例数据规范与参数化规范 | 低代码描述接口请求、断言、提取 | 已完成 | 100% | case schema、dataset schema、真实请求执行 |
| 3A | 外置数据源第一阶段 | 支持 YAML/JSON 文件、目录和 SQL 导出 JSON 作为外置数据源 | 已完成 | 100% | `data_sources.py`、`real.yaml:data_sources` |
| 3B | 参数映射第二阶段 | 支持 entities、aliases、operation_mappings、dataset_templates | 已完成 | 100% | `data_resolver.py`、模板展开闭环 |
| 3C | 多样化数据源第三阶段 | 支持 CSV/Excel 和数据库查询型数据源 | 进行中 | 50% | CSV/Excel 已完成，数据库查询型数据源待实现 |
| 4 | OpenAPI 读取与接口匹配 | 建立 BDD 与 OpenAPI 双向映射 | 已完成 | 95% | OpenAPI operation 索引、Scenario-API Trace Matrix、自动生成 feature/case/dataset |
| 5 | OpenAPI 契约、边界和异常测试 | 接入成熟工具生成多维测试 | 已完成 | 90% | OpenAPI 数据生成、递归 schema 校验、Schemathesis 入口 |
| 6 | Allure 和质量覆盖报告 | 输出执行证据和覆盖质量 | 进行中 | 90% | Allure 结果、请求响应附件、质量覆盖报告、统一质量报告、失败聚合报告 |
| 7 | AI 全链路流水线 | 串起需求到报告的持续流程 | 已完成 | 90% | AI 产物入口、模板化生成能力、一键运行脚本 |
| 8 | 主线收敛与资产清理 | 移除旧资产、示例资产和运行产物残留 | 已完成 | 100% | 干净主线目录、清理脚本、文档口径更新 |
| 9 | 真实业务接入准备 | 保留空业务入口，等待真实材料落地 | 已完成 | 100% | `api_specs/openapi/`、`features/generated*`、`test_data/cases`、`test_data/datasets` |

## 3. 阶段 0：项目目标与主线边界确认

| 任务 ID | 任务 | 输入 | 输出 | 状态 | 进度 | 验收标准 |
| --- | --- | --- | --- | --- | --- | --- |
| S0-T1 | 确认项目目标 | 用户目标 | 项目改造定义 | 已完成 | 100% | 已确认 AI-BDD + OpenAPI + 参数化 + 报告链路 |
| S0-T2 | 确认主线边界 | 当前仓库 | 主线目录约定 | 已完成 | 100% | 主线只保留通用框架、文档、空业务入口和运行脚本 |
| S0-T3 | 确认清理口径 | 用户确认 | 清理策略 | 已完成 | 100% | 示例资产、旧资产和旧文档口径均从主线移除 |

## 4. 阶段 1：文档体系与进度管控体系

| 任务 ID | 任务 | 输入 | 输出 | 状态 | 进度 | 验收标准 |
| --- | --- | --- | --- | --- | --- | --- |
| S1-T1 | 编写详细改造路线图 | 对齐后的目标 | 路线图文档 | 已完成 | 100% | 文档包含目标架构、阶段拆解、验收标准 |
| S1-T2 | 编写任务管控表 | 阶段计划 | 进度管控文档 | 已完成 | 100% | 每阶段有任务、状态、进度、验收标准 |
| S1-T3 | 建立文档更新机制 | 后续迭代需要 | 更新规则 | 已完成 | 100% | 每次阶段推进后更新状态和阻塞项 |

## 5. 阶段 2：behave 骨架与通用步骤协议

目标：让 AI 生成的 `.feature` 文件可以套用固定步骤模板，不需要每个业务场景新增 Python step。

| 任务 ID | 任务 | 输入 | 输出 | 状态 | 进度 | 验收标准 |
| --- | --- | --- | --- | --- | --- | --- |
| S2-T1 | 创建 behave 目录骨架 | 路线图 | `features/` | 已完成 | 100% | 目录存在，当前作为主线 BDD 执行入口 |
| S2-T2 | 创建 behave 生命周期文件 | behave 约定 | `features/environment.py` | 已完成 | 100% | 可初始化上下文、参数仓库、执行状态 |
| S2-T3 | 定义通用步骤模板 | AI 可执行要求 | 通用步骤协议 | 已完成 | 100% | 已创建 `docs/AI-BDD通用步骤协议.md`，并登记首批通用步骤 |
| S2-T4 | 创建通用 step | 步骤协议 | `features/steps/api_steps.py` | 已完成 | 100% | 已接入接口执行、状态码断言、字段提取、字段断言和 schema 断言 |

## 6. 阶段 3：接口用例数据规范与参数化规范

| 任务 ID | 任务 | 输入 | 输出 | 状态 | 进度 | 验收标准 |
| --- | --- | --- | --- | --- | --- | --- |
| S3-T1 | 定义接口用例 YAML 格式 | OpenAPI、低代码执行需求 | case schema | 已完成 | 100% | 已支持 method、url、headers、json、assert；响应提取通过通用步骤完成 |
| S3-T2 | 定义数据集格式 | 固定数据、环境数据、OpenAPI 生成数据 | dataset schema | 已完成 | 100% | 已支持固定数据集和 OpenAPI 生成数据集 |
| S3-T3 | 定义变量渲染规则 | Jinja2 | 参数化规则 | 已完成 | 100% | 请求中可引用环境变量、上下文参数和数据集参数 |
| S3-T4 | 定义响应提取规则 | jsonpath-ng | 通用提取步骤 | 已完成 | 100% | 通过 `保存响应字段` 通用步骤将响应字段保存给后续接口；case YAML `extract` 自动执行未实现 |
| S3-T5 | 定义断言规则 | jsonschema、JSONPath | assert 规则 | 已完成 | 100% | 已支持状态码、字段值和 OpenAPI schema 递归断言 |

## 6A. 阶段 3A：外置数据源第一阶段

| 任务 ID | 任务 | 输入 | 输出 | 状态 | 进度 | 验收标准 |
| --- | --- | --- | --- | --- | --- | --- |
| S3A-T1 | 支持 real.yaml 配置 data_sources | 外置数据路径 | 数据源配置入口 | 已完成 | 100% | 可配置 yaml/yaml_dir/json/json_dir/json_sql_export |
| S3A-T2 | 支持外置 YAML/JSON/SQL 导出 JSON 加载 | 外置数据文件 | 合并后的数据集合 | 已完成 | 100% | 可加载 datasets/entities/aliases/operation_mappings/value_pools/tables |
| S3A-T3 | 保留项目内 dataset 兜底 | `test_data/datasets` | 回退加载 | 已完成 | 100% | 外置找不到时仍可读取项目内 dataset |

## 6B. 阶段 3B：参数映射第二阶段

| 任务 ID | 任务 | 输入 | 输出 | 状态 | 进度 | 验收标准 |
| --- | --- | --- | --- | --- | --- | --- |
| S3B-T1 | 支持 entities 业务实体实例 | 商品/用户/订单等实体 | 多实例数据池 | 已完成 | 100% | 可解析 `products.normal.product_code` |
| S3B-T2 | 支持 aliases 参数别名 | 接口字段与标准字段 | 字段映射 | 已完成 | 100% | 可表达 `productCode -> product_code` |
| S3B-T3 | 支持 operation_mappings | OpenAPI operation | 最终执行 dataset | 已完成 | 100% | 可将实体字段映射成接口参数 |
| S3B-T4 | 支持 dataset_templates 自动展开 | 列式/表格式数据源 | 多组 dataset_id | 已完成 | 100% | 可展开 `product.detail.001...003` |

## 6C. 阶段 3C：多样化数据源第三阶段

| 任务 ID | 任务 | 输入 | 输出 | 状态 | 进度 | 验收标准 |
| --- | --- | --- | --- | --- | --- | --- |
| S3C-T1 | 支持 CSV/Excel 数据源 | CSV/Excel 文件 | 可执行 dataset | 已完成 | 100% | 可从表格数据生成 dataset |
| S3C-T2 | 支持数据库查询型数据源 | SQL/连接配置 | 可执行 dataset 或校验数据 | 未开始 | 0% | 可从测试库动态查询数据 |

## 6D. 参数化与数据源当前状态

已完成：

- `real.yaml` 统一管理 `base_url`、`headers` 和外置数据源。
- 接口统一走真实 HTTP，mock 相关方案已移除。
- 支持 path 参数替换、外置 YAML/JSON/JSON 目录/SQL 导出 JSON/CSV/Excel。
- 支持 `entities`、`aliases`、`operation_mappings`、`dataset_templates` 参数映射和自动展开。
- 支持按 `dataset_templates` 自动同步 feature Examples。
- 已用外部商品数据小批量展开 3 条 dataset，并完成真实接口执行验证。

还没做：

- 数据库查询型数据源。
- 全量商品数据执行验证。
- 数据源校验/预览命令增强。

## 7. 阶段 4：OpenAPI 读取与接口匹配

| 任务 ID | 任务 | 输入 | 输出 | 状态 | 进度 | 验收标准 |
| --- | --- | --- | --- | --- | --- | --- |
| S4-T1 | 定义 OpenAPI 存放规范 | OpenAPI 文档 | `api_specs/openapi/` | 已完成 | 100% | 有目录和说明 |
| S4-T2 | 接入 OpenAPI 校验工具 | openapi-spec-validator | 校验命令 | 已完成 | 100% | 能识别 OpenAPI 文档是否合法 |
| S4-T3 | 建立 operation 索引 | OpenAPI paths | operation index | 已完成 | 100% | 能按 tag、summary、operationId、path 建索引 |
| S4-T4 | 建立场景-接口匹配规则 | BDD 场景、OpenAPI | 匹配结果 | 已完成 | 90% | 已输出候选接口、匹配理由、置信度，AI 语义匹配可后续增强 |
| S4-T5 | 创建追踪矩阵模板 | 匹配结果 | trace matrix | 已完成 | 100% | 能追踪需求、场景、接口、数据、结果 |
| S4-T6 | 从 OpenAPI 自动生成 feature/case/dataset | OpenAPI operation | 可执行产物 | 已完成 | 100% | 已提供 `scripts/generate_openapi_artifacts.py` |

## 8. 阶段 5：OpenAPI 契约、边界和异常测试

| 任务 ID | 任务 | 输入 | 输出 | 状态 | 进度 | 验收标准 |
| --- | --- | --- | --- | --- | --- | --- |
| S5-T1 | 接入 Schemathesis | OpenAPI 文档 | 契约测试命令 | 已完成 | 80% | 已提供 `scripts/run_schemathesis_contract.py`，真实服务需 base_url |
| S5-T2 | 配置正向/异常策略 | OpenAPI schema | 测试生成策略 | 已完成 | 90% | 已生成 query/body 正向、空值、缺失等数据集 |
| S5-T3 | 输出契约测试结果 | Schemathesis | JUnit/Allure/日志 | 未开始 | 0% | 结果可进入质量报告 |
| S5-T4 | 汇总 OpenAPI 覆盖情况 | trace matrix | operation 覆盖数据 | 已完成 | 100% | 已生成 BDD-OpenAPI 追踪矩阵和统一报告 |
| S5-T5 | 响应 schema 递归校验 | OpenAPI response schema | schema assertion | 已完成 | 100% | 已支持 `$ref/allOf/object/array/required/type` |

## 9. 阶段 6：Allure 和质量覆盖报告

| 任务 ID | 任务 | 输入 | 输出 | 状态 | 进度 | 验收标准 |
| --- | --- | --- | --- | --- | --- | --- |
| S6-T1 | 接入 allure-behave | behave 执行 | allure-results | 已完成 | 100% | 每个 scenario 有执行记录 |
| S6-T2 | 附加请求响应证据 | 执行上下文 | Allure 附件 | 已完成 | 100% | 已附加请求和响应 JSON |
| S6-T3 | 生成质量覆盖报告 | trace matrix、最终场景结果 | 覆盖报告 | 已完成 | 100% | 已展示 BDD 场景、OpenAPI operation、匹配置信度和最终场景状态 |
| S6-T4 | failed 与 blocked/skipped 原因聚合 | 执行结果 | 失败聚合报告 | 进行中 | 45% | 已输出 failed 根因聚合；blocked/skipped 原因细分待增强 |
| S6-T5 | 生成统一质量报告 | 多报告源 | unified report | 已完成 | 100% | 已提供 `scripts/generate_unified_quality_report.py` |

## 10. 阶段 7：AI 全链路流水线

| 任务 ID | 任务 | 输入 | 输出 | 状态 | 进度 | 验收标准 |
| --- | --- | --- | --- | --- | --- | --- |
| S7-T1 | 固化需求输入规范 | 原型、截图、docs | 输入模板 | 已完成 | 80% | 已建立 `docs_prd/raw/`，真实材料待补充 |
| S7-T2 | 固化澄清问题输出规范 | 需求材料 | questions.md | 已完成 | 80% | 已提供模板化生成入口 |
| S7-T3 | 固化范式 PRD 输出规范 | 需求模板 | normalized PRD | 已完成 | 80% | 已提供模板化生成入口 |
| S7-T4 | 固化 BDD 生成规范 | testcase-bdd-sdd-skill | feature + 方法论 | 已完成 | 85% | 已保留方法论目录和通用步骤约束 |
| S7-T5 | 串联执行和报告 | feature、OpenAPI、数据源 | 端到端报告 | 已完成 | 80% | 已提供 `scripts/run_ai_bdd_pipeline.py`，真实业务材料接入后可运行 |

## 11. 阶段 8：主线收敛与资产清理

| 任务 ID | 任务 | 输入 | 输出 | 状态 | 进度 | 验收标准 |
| --- | --- | --- | --- | --- | --- | --- |
| S8-T1 | 清理示例业务资产 | 示例目录、示例脚本、示例报告 | 干净业务入口 | 已完成 | 100% | 主线不再混放示例业务资产 |
| S8-T2 | 清理旧资产目录 | 旧资产目录和相关文档口径 | 干净主线目录 | 已完成 | 100% | 旧资产目录已删除，文档不再引用旧资产 |
| S8-T3 | 清理缓存和可再生成报告 | `__pycache__`、`.pytest_cache`、临时 Allure 产物 | 干净工作目录结构 | 已完成 | 100% | 主线无 Python 缓存目录，Allure 临时产物可通过脚本再生成 |
| S8-T4 | 更新主线入口文档 | 当前目录结构 | `README.md`、运行手册、进度表更新 | 已完成 | 100% | 打开项目即可识别当前主线和真实业务入口 |

## 12. 阶段 9：真实业务接入准备

| 任务 ID | 任务 | 输入 | 输出 | 状态 | 进度 | 验收标准 |
| --- | --- | --- | --- | --- | --- | --- |
| S9-T1 | 新增 AI-BDD 生成产物清理脚本 | 当前 reports、生成资产和缓存目录 | `scripts/clean_ai_bdd_artifacts.py` | 已完成 | 100% | 支持 `--dry-run`，旧 `clean_runtime_outputs.py` 保留为兼容入口 |
| S9-T2 | 保留真实业务入口目录 | 主线目录 | `.gitkeep` 和 README | 已完成 | 100% | `api_specs/openapi/`、`features/generated*`、`test_data/cases`、`test_data/datasets` 可直接接入真实材料 |
| S9-T3 | 一键脚本空目录保护 | 无真实 OpenAPI/feature 的主线 | 友好提示 | 已完成 | 100% | 无真实材料时提示并退出，不报错、不误生成 |

## 13. 当前阻塞与待确认项

| ID | 类型 | 问题 | 影响 | 当前处理 |
| --- | --- | --- | --- | --- |
| B-001 | 资料 | 缺少真实业务 OpenAPI | 无法验证真实业务接口匹配 | 真实 OpenAPI 需放入 `api_specs/openapi/` |
| B-002 | 数据 | 缺少真实测试账号、测试环境和鉴权方式 | 真实业务链路无法稳定执行 | 真实数据可放入外置 data_sources 或项目内 datasets |
| B-003 | AI | 当前未接入真实大模型自动生成 | 需求澄清和 PRD 转换仍以模板化可插拔入口为主 | 已固定输入输出目录，后续接入 AI 调用 |
| B-004 | 真实环境 | 缺少真实 base_url、真实鉴权、测试账号 | 无法证明真实服务联通 | 已提供 `test_data/env/real.example.yaml` 和 `test_data/env/real.yaml` 配置入口 |
| B-005 | 真实业务 | 当前主线为空业务入口，等待真实需求和真实 OpenAPI | 暂无可执行真实业务用例 | 真实材料放入主线入口目录后再执行 |

## 14. 下一步任务

| 优先级 | 下一步 | 目标 |
| --- | --- | --- |
| P0 | 接入真实业务 OpenAPI | 把真实接口文档放入 `api_specs/openapi/` |
| P0 | 接入真实业务测试数据 | 用真实业务参数驱动真实 HTTP 执行 |
| P1 | 支持数据库查询型数据源 | 支持测试环境动态数据来源 |
| P1 | 基于真实业务链路补充 BDD 场景 | 用真实 PRD/OpenAPI 验证需求到执行闭环 |
| P1 | 增强 Schemathesis 契约测试结果汇总 | 将真实契约测试结果并入质量报告 |
| P1 | 增强阻塞和跳过原因聚合 | 让质量报告能稳定暴露 blocked/skipped 原因 |
| P2 | 接入 AI 语义匹配 | 提升场景-接口匹配准确率 |

## 15. 每次迭代更新规则

每次推进项目后，都应更新：

- 阶段进度总表
- 当前阶段任务状态
- 当前阻塞与待确认项
- 下一步任务

更新口径：

- 有文件或代码产出，任务进度才能提升。
- 未验证的任务不能标记为已完成。
- 缺接口、缺数据、缺环境时标记阻塞。
- blocked、failed、skipped 必须保留原因。
