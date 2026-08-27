---
name: autotestmart-ai-orchestrator
description: 在 AutoTestMart 项目中编排从仓库外需求材料和 OpenAPI 到需求澄清、测试设计、人工评审、Binding、测试数据、正式接口执行、失败分析和质量报告的 G0-G9 闭环。用户要求启动新项目测试、读取需求生成用例、匹配接口、运行接口测试、调试失败或汇总报告时使用。
---

# AutoTestMart AI 编排

## 目标与边界

以当前交互 AI（Codex 或 Claude Code）作为编排层，以 `autotestmart` CLI 作为确定性核心。核心状态、资产协议和执行引擎不得依赖特定 AI 私有格式，支持在不同交互 AI 之间切换。正式材料和产物只允许存在于配置声明的仓库外 workspace。

不得替代人工确认业务规则、设计态用例、Binding、测试数据证据或副作用授权。不得无来源编造测试数据；批量数据必须通过受控造数生成（声明 spec 与种子，产物可追溯）并经 G4 人工确认。不得为了通过而静默修改预期结果。

## 启动协议

1. 找到用户指定的外置 `ai-bdd.yaml`；没有明确路径时询问，不得猜测或使用仓库内模板作为正式配置。用户可以用一句话启动，例如“使用 `/absolute/path/ai-bdd.yaml` 开始这个需求的接口测试”。
2. 完整读取相邻的 `../testcase-bdd-sdd-skill/SKILL.md`。需要详细测试设计方法或 Gherkin 协议时，再读取它路由的 reference。
3. 读取 `references/workflow.md` 和 `references/gates.md`。
4. 先执行只读前置检查，把当前发现的全部缺失一次告诉用户；用户回复后，在授权范围内补充外置配置并重新检查：

   ```bash
   autotestmart --config /absolute/path/ai-bdd.yaml ai preflight --json-output
   ```

5. 前置通过后执行：

   ```bash
   autotestmart --config /absolute/path/ai-bdd.yaml ai init --reviewer "<测试人员>"
   autotestmart --config /absolute/path/ai-bdd.yaml ai status --json-output
   ```

   `ai init` 显式刷新并原子持久化门禁；`ai status` 只读现有状态，不展开无关 secret、不更新 `updated_at`。尚未初始化时不得用 `status` 隐式创建会话。

6. 根据当前门禁继续。`autotestmart ai pipeline` 是唯一正式执行入口；不得调用或重新引入普通 `run/pipeline/contract`。

## 交互规则

- 主动读取 `input` 中的需求材料和 OpenAPI，不要求测试人员重复粘贴已提供内容。至少需要一种需求材料；只有 OpenAPI 时停止，不进入敏捷接口测试。
- 同一需求材料目录内的文档、原型图和截图视为一个需求。先识别图片中的范围、对象、流程、规则、预期和异常，再用文档补全；收集全部图文差异后一次请用户澄清。
- PDF、Word、原型图或截图需要合并成一份规范化 Markdown，并通过 `ai record-requirement` 写入原材料目录下最新的 `normalized/YYYYMMDD-NN.md`。原材料变化后必须生成新编号。
- 将歧义、矛盾、缺失规则、环境和鉴权问题转成清晰问题；等待回答后再完善需求理解。
- 用户明确确认需求理解后，记录 G1；用户明确确认设计态用例后，记录 G2。沉默、未回复和 AI 自评不构成人工确认。
- Binding 只能生成 candidate；测试人员核对 operation identity、Case、Dataset、断言、effect 和评审信息，填写 operations 后必须通过 `binding approve` 生成当前内容的 `reviewed_fingerprint`，不得手填 confirmed 指纹。
- 数据修正必须引用需求、OpenAPI example/default/const/enum、命名查询、用户明确回答或受控造数 spec（`generated_data` 证据必须指向受控造数目录内真实存在的 spec 或锚定文件），并为每个 `evidence_required_fields` 条目写入结构化 evidence；记录证据和差异后才能确认 G4。
- 数据库写入或其他副作用存在时必须单独确认 G6。
- `environment.kind` 只允许 `test/release`；`release` 禁止正式执行。环境名称、类型或地址变化后，按门禁规则重新确认 G4/G6，并重新取得执行确认。
- 每次 `ai pipeline` 前执行 `ai approve-execution`。确认只使用一次，并与当前资产、环境、副作用、tags 和 Allure 参数绑定；失败重跑也要重新确认。
- 同一 workspace 同时只编排一个写入任务；不得自行扩展到多 workspace 调度或并发压测。
- 执行失败后先读取外置报告和证据，记录根因与受控修改，再重试；达到 G8 上限立即停止并向用户报告。

## 完成条件

只有 G9 为 `passed` 才能宣称闭环完成。最终向测试人员汇总：确认过的范围、执行环境、`run_id`、Scenario ID 覆盖、互斥的 Scenario Instance 通过/失败数量、未自动化项、失败迭代、run 隔离报告绝对路径和仍需人工处理的问题。
