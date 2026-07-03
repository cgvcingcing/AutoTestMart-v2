# AutoTestMart-v2

本项目当前主线是 AI 驱动的 BDD 接口自动化项目，目标链路是：

```text
需求材料
  -> AI 澄清需求
  -> AI 转范式 PRD
  -> AI 生成可执行 BDD feature
  -> 框架读取 OpenAPI 匹配接口
  -> 根据 BDD 场景、OpenAPI schema、数据源生成参数化测试数据
  -> behave 执行
  -> Allure 报告和质量覆盖报告
```

## 主线目录

| 目录/文件 | 作用 |
| --- | --- |
| `bdd_framework/` | BDD/OpenAPI 接口自动化通用执行能力 |
| `features/` | behave feature 与通用步骤 |
| `api_specs/openapi/` | OpenAPI 文档 |
| `test_data/` | 接口用例、参数化数据、运行参数 |
| `docs_prd/` | 原始需求、澄清问题、范式 PRD |
| `scripts/` | 生成、执行、报告脚本 |
| `reports/quality_coverage/` | 质量覆盖报告 |
| `testcase-bdd-sdd-skill/` | BDD 用例生成方法论 |
| `requirements-bdd.txt` | AI-BDD 主线依赖 |

## 一键运行

```bash
venv/bin/python scripts/run_ai_bdd_pipeline.py
```

该命令会生成 OpenAPI 参数化数据、生成 OpenAPI BDD 产物、执行 behave，并输出质量覆盖报告。若本机安装 Allure CLI，也会生成 Allure HTML 报告。

运行前如需清理本地或外置 AI-BDD 生成产物：

```bash
venv/bin/python scripts/clean_ai_bdd_artifacts.py
```

预览将清理哪些文件：

```bash
venv/bin/python scripts/clean_ai_bdd_artifacts.py --dry-run
```

`scripts/clean_runtime_outputs.py` 作为旧命名兼容入口保留，实际会转调新的清理脚本。

## 重要文档

- `docs/AI-BDD运行手册.md`
- `docs/AI-BDD通用步骤协议.md`
- `docs/AI-BDD项目进度与任务管控表.md`
- `docs/AI驱动BDD接口自动化项目详细改造路线图.md`
