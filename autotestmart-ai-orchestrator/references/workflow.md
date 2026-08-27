# AI 编排层全链路工作流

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

## 1. 前置检查与初始化

- 先执行 `ai preflight --json-output`。一次列出当前可发现的配置标识、环境、路径、材料、OpenAPI、operation 和鉴权缺失；不拆成多轮逐项追问。
- 配置缺少 `environment.kind` 时询问用户并补入 `test` 或 `release`；不得默认替用户选择。`release` 可以配置和分析，但不能正式执行。
- 前置通过后执行 `ai init --reviewer "<测试人员>"`，再执行只读的 `ai status --json-output`；同一 workspace 后续评审必须使用同一身份。
- 读取 `inputs.raw_requirements`、可选的 `inputs.normalized_prd` 和 `inputs.openapi` 指向的外置文件。未配置需求材料、材料路径为空或只有 OpenAPI 时阻断，当前不支持敏捷接口测试。

## 2. 需求证据与澄清

- 同一 workspace 中的全部需求材料视为同一需求。存在原型图或截图时先图后文：从图片识别方案、需求点、功能点、范围、对象、预期效果和异常场景，再用文档补充。
- 图与文不一致时先收集所有差异，再一次输出给用户澄清；澄清结果替代冲突材料成为当前事实。
- PDF、Word、原型图或截图需要生成一份合并后的规范化正文。将 AI 整理好的临时 Markdown 交给：

  ```bash
  autotestmart --config "$CFG" ai record-requirement /absolute/path/to/content.md
  ```

  框架把文件写到原材料目录的 `normalized/YYYYMMDD-NN.md`。同日编号递增；原材料变化后旧记录过期，重新生成新编号。
- 输出需求事实、假设、矛盾、缺失项和澄清问题。
- 把过程记录放在 `<workspace.root>/generated/orchestration/`，不得写入框架仓库。
- 用户确认需求理解后执行：

  ```bash
  autotestmart --config "$CFG" ai approve G1 --reviewer "<测试人员>" --note "<确认结论>"
  ```

## 3. 测试设计

- 按 `testcase-bdd-sdd` Skill 选择测试设计方法并生成设计态 Gherkin、覆盖矩阵和风险清单。
- 先向用户展示评审版本。用户明确确认后，才把正式 `.feature` 放入 `inputs.bdd_design` 指向的外置目录。
- 执行：

  ```bash
  autotestmart --config "$CFG" ai approve G2 --reviewer "<测试人员>" --note "<确认结论>"
  ```

## 4. 执行资产和 Binding

执行：

```bash
autotestmart --config "$CFG" ai prepare
```

该命令生成 Case/Dataset 和 candidate Binding。AI 应逐场景比对需求、Gherkin、完整 OpenAPI operation identity 和 operation effect，给出推荐，但不得自行 confirmed。测试人员填写 operations 后执行 `binding approve <SCENARIO_ID> --reviewer ... --note ...` 原子生成 reviewed_fingerprint；随后执行 `ai refresh`，再用只读 `ai status` 核对 G3。

OpenAPI 或设计输入发生变化后，旧的 prepared 资产版本会自动失效；必须重新执行 `ai prepare`，再重新评审 Binding 和受影响的 Case/Dataset。

## 5. 测试数据证据

- 只修复 referenced Case/Dataset 中的 `unresolved_fields`，并为对应 `evidence_required_fields` 写入结构化 evidence。
- 允许的证据：需求原文、用户澄清、OpenAPI 显式 example/default/const/enum、受控外部数据源（含受控造数的 spec 与锚定数据，即 `generated_data` 证据）或命名查询。
- 禁止把未声明的猜测值伪装成可执行数据；受控造数产物必须携带 `generated_data` 证据（指向受控造数目录内真实存在的 spec 或锚定文件）并经 G4 人工确认。禁止通过修改 expected status/assertion 迎合实际响应。
- 展示修改差异和证据，用户确认后执行：

  ```bash
  autotestmart --config "$CFG" ai approve G4 --reviewer "<测试人员>" --note "<证据与差异>"
  ```

- 如存在非只读/未知 HTTP operation、数据库写能力或 database mutation，再单独确认 G6。

## 6. dry-run 与受控执行

`ai pipeline` 内部先执行 compile 和 dry-run。dry-run 只验证 Feature、步骤和执行计划，不发送请求，也不能证明真实测试数据有效。compile 或 dry-run 失败时 G5 blocked，不生成正式 run，不进入失败迭代。

每次正式运行前取得一次性确认：

```bash
autotestmart --config "$CFG" ai approve-execution \
  --reviewer "<测试人员>" \
  --note "<项目、需求、环境、范围和副作用确认>"
```

若正式执行使用 `--tags` 或 `--allure`，批准命令必须带相同参数。确认与当前需求、OpenAPI、设计、Binding、数据、环境和副作用绑定，使用后即失效；失败重试同样重新确认。`kind=release` 不得批准或执行。

执行唯一 AI 闭环入口：

```bash
autotestmart --config "$CFG" ai pipeline
```

该入口复用已评审 Case/Dataset，不会重新生成并覆盖人工修正的数据；并强制检查 G0-G8、编译和 dry-run。

同一 workspace 同时只允许一个写入型 AI 编排任务。锁限制编排，不代表支持模拟并发用户；当前不增加并发压测和多 workspace 调度。

## 7. 失败分析与有限迭代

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
6. 在 G8 允许的次数内重新执行 `ai approve-execution`，再执行 `ai pipeline`。

## 8. 报告汇总

读取 `ai status --json-output`、`latest-run.yaml`、对应 `reports/.../runs/<run_id>/` 和 `runtime/runs/<run_id>/performance_summary.yaml`。报告必须显示项目、需求、环境和 run_id。G9 未通过时不得宣称完成；应明确报告阻塞门禁和下一步人工动作。Scenario ID 覆盖、Scenario Instance 结果和 Operation 结果必须分开汇总；性能结论必须引用阶段或 Operation 的实际耗时证据。
