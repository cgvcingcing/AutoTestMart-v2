---
name: autotestmart-ai-orchestrator
description: 在 AutoTestMart 项目中编排从外置需求材料和 OpenAPI 文档到需求澄清、测试设计、人工评审、Binding、测试数据、接口自动化执行、失败分析迭代和质量报告的完整闭环。用户要求读取需求生成用例、匹配接口、运行接口测试、调试失败或汇总报告时使用。
---

# AutoTestMart AI 编排

## 目标与边界

以 Codex 作为交互式 AI 编排层，以 `autotestmart` CLI 作为确定性执行层。正式材料和产物只允许存在于配置声明的仓库外 workspace。

不得替代人工确认业务规则、设计态用例、Binding、测试数据证据或副作用授权。不得编造测试数据，不得为了通过而静默修改预期结果。

## 启动协议

1. 找到用户指定的外置 `ai-bdd.yaml`；没有明确路径时询问，不得猜测或使用仓库内模板作为正式配置。
2. 完整读取相邻的 `../testcase-bdd-sdd-skill/SKILL.md`。需要详细测试设计方法或 Gherkin 协议时，再读取它路由的 reference。
3. 读取 `references/workflow.md` 和 `references/gates.md`。
4. 执行：

   ```bash
   autotestmart --config /absolute/path/ai-bdd.yaml ai init
   autotestmart --config /absolute/path/ai-bdd.yaml ai status --json-output
   ```

   `ai init` 显式刷新并原子持久化门禁；`ai status` 只读现有状态，不展开无关 secret、不更新 `updated_at`。尚未初始化时不得用 `status` 隐式创建会话。

5. 根据当前门禁继续，不得绕过未通过门禁直接调用正式执行。

## 交互规则

- 主动读取 `input` 中的需求材料和 OpenAPI，不要求测试人员重复粘贴已提供内容。
- 将歧义、矛盾、缺失规则、环境和鉴权问题转成清晰问题；等待回答后再完善需求理解。
- 用户明确确认需求理解后，记录 G1；用户明确确认设计态用例后，记录 G2。沉默、未回复和 AI 自评不构成人工确认。
- Binding 只能生成 candidate；测试人员核对 operation identity、Case、Dataset、断言、effect 和评审信息，填写 operations 后必须通过 `binding approve` 生成当前内容的 `reviewed_fingerprint`，不得手填 confirmed 指纹。
- 数据修正必须引用需求、OpenAPI example/default/const/enum、命名查询或用户明确回答，并为每个 `evidence_required_fields` 条目写入结构化 evidence；记录证据和差异后才能确认 G4。
- 数据库写入或其他副作用存在时必须单独确认 G6。
- 执行失败后先读取外置报告和证据，记录根因与受控修改，再重试；达到 G8 上限立即停止并向用户报告。

## 完成条件

只有 G9 为 `passed` 才能宣称闭环完成。最终向测试人员汇总：确认过的范围、执行环境、`run_id`、Scenario ID 覆盖、互斥的 Scenario Instance 通过/失败数量、未自动化项、失败迭代、run 隔离报告绝对路径和仍需人工处理的问题。
