# AutoTestMart-v2

AutoTestMart-v2 当前主线是“设计态业务 BDD + 可审查接口 Binding + 编译式执行”的 AI 驱动接口自动化框架。

```text
外置输入 + 外置配置
  → 范式 PRD
  → 测试用例 Skill 生成设计态业务 Gherkin
  → 场景可观测性分类
  → 匹配 OpenAPI 接口集
  → 生成人工可审查 Binding
  → 生成 case / dataset / JSONPath 断言协议
  → 编译 Behave 通用步骤 Feature
  → 参数化 HTTP 执行
  → Allure + 质量覆盖报告
```

核心边界：

- 设计态业务 Gherkin 是唯一测试设计事实源。
- 执行态 Feature 是根据 `confirmed` Binding 重新生成的编译产物。
- UI-only 场景保留为 `e2e_pending`，当前阶段不转换为接口断言，也不计 passed/failed。
- 正式运行只接受 `--config` 或 `AI_BDD_CONFIG` 指向的外置配置；仓库业务资产 fallback 默认禁止。
- 仓库只保留脱敏配置示例、JSON Schema、框架测试 fixture 和实现代码，不保存真实环境配置或真实业务输入。

## 目录职责

| 目录/文件 | 作用 |
| --- | --- |
| `bdd_framework/` | 外置工作区、场景分类、Binding、编译、执行和报告能力 |
| `features/` | Behave 通用执行步骤与框架支持；不是正式业务设计输入目录 |
| `scripts/` | 资产生成、Binding、编译、执行、契约测试和报告入口 |
| `config/schema/` | 外置工作区配置 JSON Schema |
| `config/examples/` | 可入库的脱敏配置示例 |
| `tests/fixtures/` | 仅供 `--project-fixtures` 使用的仓库内框架测试资产 |
| `testcase-bdd-sdd-skill/` | 设计态业务 Gherkin 的测试设计方法与输出契约 |
| `docs/` | 运行、协议、进度和路线图 |

仓库中的 `api_specs/`、`test_data/`、`docs_prd/`、`reports/` 可保留历史资产或说明，但不再作为正式运行的隐式输入/输出 fallback。

## 快速开始

```bash
venv/bin/pip install -r requirements-bdd.txt
cp config/examples/ai-bdd-workspace.example.yaml /path/to/external-workspace/ai-bdd.yaml
export TEST_TOKEN='replace-me'
venv/bin/python scripts/run_ai_bdd_pipeline.py --config /path/to/external-workspace/ai-bdd.yaml
```

首次生成 Binding 时，API 场景通常为 `candidate`。人工核对并将正确映射改为 `confirmed` 后再次运行；严格模式不会把机器候选静默当成已确认映射。

生成上游设计资产：

```bash
venv/bin/python scripts/run_ai_artifact_pipeline.py --config /path/to/external-workspace/ai-bdd.yaml
```

运行仓库 fixture 仅用于框架测试：

```bash
venv/bin/python scripts/run_ai_bdd_pipeline.py --project-fixtures
```

## 重要文档

- `docs/AI-BDD运行手册.md`
- `docs/AI-BDD通用步骤协议.md`
- `docs/AI-BDD项目进度与任务管控表.md`
- `docs/AI驱动BDD接口自动化项目详细改造路线图.md`
