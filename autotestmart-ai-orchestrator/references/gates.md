# AI 编排门禁

| 门禁 | 类型 | 通过条件 |
| --- | --- | --- |
| G0 输入安全 | 自动 | 外置需求材料和 OpenAPI 存在，路径安全 |
| G1 需求完整性 | 人工 | 测试人员确认需求事实、假设和澄清结果 |
| G2 测试设计 | 人工 | 测试人员确认设计方法、Gherkin、覆盖和未解决项 |
| G3 Binding | 自动+人工证据 | API 场景均为结构合法、带评审信息且 reviewed_fingerprint 匹配当前内容的 confirmed Binding |
| G4 测试数据证据 | 人工 | referenced Case/Dataset 存在、无 unresolved_fields，每个 evidence_required_fields 均有结构化来源证据 |
| G5 编译与 dry-run | 自动 | Binding/Case/Dataset identity 校验、编译和 dry-run 通过 |
| G6 副作用 | 自动+人工 | 全部 operation 明确只读且无数据库写能力时 N/A；非只读/未知 HTTP operation 或数据库 mutation 必须单独人工授权 |
| G7 预期锁定 | 自动 | 设计、Binding 断言和期望状态指纹未被静默修改 |
| G8 失败迭代 | 自动 | 未超过配置的失败迭代上限，且重试前已记录失败分析 |
| G9 报告完整性 | 自动 | 正式全量执行成功；run_id、Execution summary、latest-run 和六类 run 隔离报告严格一致；全部目标 Scenario Instance 具备互斥 passed 终态；持久化证据通过脱敏边界 |

门禁证据保存在 `<workspace.root>/generated/orchestration/state.yaml`。需求、设计、Binding 内容、数据、预期、副作用集合或写配置变化会使相应人工确认自动失效；带 `--tags` 的部分执行不能通过完整闭环 G9。
