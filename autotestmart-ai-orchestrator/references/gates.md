# AI 编排门禁

| 门禁 | 类型 | 通过条件 |
| --- | --- | --- |
| G0 输入安全 | 自动 | 项目/需求/环境标识齐全；至少一种外置需求材料存在且规范化记录未过期；OpenAPI 合法并包含 operation；路径安全 |
| G1 需求完整性 | 人工 | 测试人员确认需求事实、假设和澄清结果 |
| G2 测试设计 | 人工 | 测试人员确认设计方法、Gherkin、覆盖和未解决项 |
| G3 Binding | 自动+人工证据 | API 场景均为结构合法、带评审信息且 reviewed_fingerprint 匹配当前内容的 confirmed Binding |
| G4 测试数据证据 | 人工 | referenced Case/Dataset 存在、无 unresolved_fields，每个 evidence_required_fields 均有结构化来源证据；generated_data 证据必须指向受控造数目录内真实存在的 spec 或锚定文件 |
| G5 编译与 dry-run | 自动 | Binding/Case/Dataset identity 校验、编译和 Behave dry-run 通过；不包含正式 HTTP 结果 |
| G6 副作用 | 自动+人工 | 全部 operation 明确只读且无数据库写能力时 N/A；非只读/未知 HTTP operation 或数据库 mutation 必须单独人工授权 |
| G7 预期锁定 | 自动 | 设计、Binding 断言和期望状态指纹未被静默修改 |
| G8 失败迭代 | 自动 | 未超过配置的失败迭代上限，且重试前已记录失败分析 |
| G9 报告完整性 | 自动 | 正式全量执行成功；项目、需求、环境、run_id、Execution summary、performance summary、latest-run 和六类 run 隔离报告严格一致；全部目标 Scenario Instance 具备互斥 passed 终态 |

门禁证据保存在 `<workspace.root>/generated/orchestration/state.yaml`。需求、设计、Binding、数据、预期或副作用变化会使相应确认失效。环境名称、`kind` 或 `base_url` 变化时保留 G1/G2/G3，使 G4/G5/G6/G9 和执行确认失效；无副作用时 G6 刷新为 `not_applicable`。

正式执行确认不属于可复用门禁：每次执行都通过 `ai approve-execution` 单独取得，使用一次即失效，并与 `--tags`、`--allure` 一起校验。`kind=release` 不能批准，带 `--tags` 的部分执行不能通过完整闭环 G9。
