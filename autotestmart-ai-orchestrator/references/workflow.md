# Codex 全链路工作流

固定主链路：

```text
AI 读取 Skill
→ 主动分析需求
→ 向测试人员提问澄清
→ 根据回答完善测试用例
→ AI 评审接口匹配
→ 基于证据修正测试数据
→ 执行失败后分析并受控迭代
→ 汇总报告
```

## 1. 初始化与需求澄清

- 执行 `ai init` 显式刷新门禁，再执行只读的 `ai status --json-output`；不得把 status 读取本身当作状态变化证据。
- 读取 `inputs.raw_requirements`、`inputs.normalized_prd` 和 `inputs.openapi` 指向的外置文件。
- 输出需求事实、假设、矛盾、缺失项和澄清问题。
- 把过程记录放在 `<workspace.root>/generated/orchestration/`，不得写入框架仓库。
- 用户确认需求理解后执行：

  ```bash
  autotestmart --config "$CFG" ai approve G1 --reviewer "<测试人员>" --note "<确认结论>"
  ```

## 2. 测试设计

- 按 `testcase-bdd-sdd` Skill 选择测试设计方法并生成设计态 Gherkin、覆盖矩阵和风险清单。
- 先向用户展示评审版本。用户明确确认后，才把正式 `.feature` 放入 `inputs.bdd_design` 指向的外置目录。
- 执行：

  ```bash
  autotestmart --config "$CFG" ai approve G2 --reviewer "<测试人员>" --note "<确认结论>"
  ```

## 3. 执行资产和 Binding

执行：

```bash
autotestmart --config "$CFG" ai prepare
```

该命令生成 Case/Dataset 和 candidate Binding。Codex应逐场景比对需求、Gherkin、完整 OpenAPI operation identity 和 operation effect，提出推荐但不得自行 confirmed。测试人员填写 operations 后执行 `binding approve <SCENARIO_ID> --reviewer ... --note ...` 原子生成 reviewed_fingerprint；随后执行 `ai refresh`，再用只读 `ai status` 核对 G3。

OpenAPI 或设计输入发生变化后，旧的 prepared 资产版本会自动失效；必须重新执行 `ai prepare`，再重新评审 Binding 和受影响的 Case/Dataset。

## 4. 测试数据证据

- 只修复 referenced Case/Dataset 中的 `unresolved_fields`，并为对应 `evidence_required_fields` 写入结构化 evidence。
- 允许的证据：需求原文、用户澄清、OpenAPI 显式 example/default/const/enum、受控外部数据源或命名查询。
- 禁止把猜测值伪装成可执行数据；禁止通过修改 expected status/assertion 迎合实际响应。
- 展示修改差异和证据，用户确认后执行：

  ```bash
  autotestmart --config "$CFG" ai approve G4 --reviewer "<测试人员>" --note "<证据与差异>"
  ```

- 如存在非只读/未知 HTTP operation、数据库写能力或 database mutation，再单独确认 G6。

## 5. 受控执行

执行唯一 AI 闭环入口：

```bash
autotestmart --config "$CFG" ai pipeline
```

该入口复用已评审 Case/Dataset，不重新生成覆盖人工修正；并强制检查 G0-G8、编译和 dry-run。

## 6. 失败分析与有限迭代

失败时：

1. 读取质量报告、失败用例、执行证据和日志。
2. 分类为环境、鉴权、接口契约、Binding、测试数据、框架缺陷或真实业务缺陷。
3. 不得修改已经锁定的业务预期以制造通过。
4. 执行：

   ```bash
   autotestmart --config "$CFG" ai failure-note \
     --cause "<证据支持的根因>" \
     --action "<受控修改>" \
     --evidence "/absolute/path/to/evidence"
   ```

5. 数据发生变化时重新完成 G4；Binding/设计发生变化时按失效门禁重新评审。
6. 在 G8 允许的次数内再次执行 `ai pipeline`。

## 7. 报告汇总

读取 `ai status --json-output`、`latest-run.yaml`、对应 `reports/.../runs/<run_id>/` 和 `runtime/runs/<run_id>/performance_summary.yaml`。G9 未通过时不得宣称完成；应明确报告阻塞门禁和下一步人工动作。Scenario ID 覆盖、Scenario Instance 结果和 Operation 结果必须分开汇总；性能结论必须引用阶段或 Operation 的实际耗时证据。
