# AutoTestMart

轻型本地 QA Agent 工具包：通过 Claude Code、Codex、ZCode 等交互端读取仓库外需求资料、Charles 抓包和样本数据，集中交付分轮结果与待确认问题，并在用户批注后持续修订。

> 旧版 OpenAPI / G0–G9 编排实现保留在 Git 历史（`1362bef`，已同步至 `release`、`main` 分支），当前开发分支只保留轻型 `qa-agent` 主线、共享测试设计 Skill 与精简基础设施。

## 当前能力

- **简易路径配置**：用户只需在仓库外填写 `requirements`、`interfaces`、`samples`（可选 `output_dir`），示例见 `config/templates/qa-agent.paths.example.yaml`。
- **多格式资料读取与图文核对**：
  - 支持 Markdown、TXT、HTML、Word（`.docx`）、PDF、CSV/TSV、Excel（`.xlsx`/`.xlsm`/`.xls`）、JSON/YAML 及截图；
  - HTML 只读取正文（`article`/`main`），跳过侧栏目录、导航和页脚，内嵌 base64 图片与相对路径图片自动导出到项目记录目录并在正文标注位置；超过 2000 像素的大图自动生成缩略图和带重叠切块（`qa-agent visuals` 列出路径）；
  - 带图片的资料须由交互端逐张阅读并声明 `visuals_reviewed: true` 才能提交草稿。
- **Charles 抓包只读整理与脱敏**：
  - 支持 `.har`、`.chlsj` 及结构匹配的 `.json` 抓包，以及保存为文本的 `.curl`；
  - 原始抓包只读不改；派生的接口清单中请求头仅保留 `Content-Type` / `Accept` 的值，其余请求头与 Cookie 仅留字段名、值统一脱敏为 `***REDACTED***`，Query/JSON/表单/URL 中的凭据、签名和票据统一脱敏；只读不重放，主机仅作线索。
- **设计态 Gherkin 自动检查**：
  - 提交 `design` 草稿时自动校验 Gherkin 语法、非空场景、`@SCN-*` 唯一、范围标签互斥且不泄漏 URL / 接口路径 / JSONPath / `operationId`，并写入场景统计；`qa-agent check-gherkin <file>` 可提前自查。
- **单需求分轮交付与整份批注**：
  - 缺少某类资料的任务本轮跳过并汇总进问题文档，无依赖的其他任务照常完成；后续补齐原先空缺的资料组可直接继续，不被误判为切换需求；
  - 每轮在 `output_dir`（默认当前用户 `Downloads`）输出 `任务结果-*.md` 与 `待确认问题-*.md`，用户任意修改问题文档后调用 `feedback` 读取整份变更与差异，直到用户明确 `stop`。

产品约定与演进路线见 [轻型 QA Agent 产品约定与实施计划](docs/轻型QA-Agent产品约定与实施计划.md)。后续按**控制面工作台 + 三通道混合执行（外部领域执行器插件 / 轻量抓包探针 / 人工 Gherkin 清单回填）+ 统一测试报告**分阶段推进；执行清单回填、外部执行器接入、轻量抓包探针、规则记忆与意图式造数尚未实现。

## 共享 Skill

- [qa-agent/SKILL.md](qa-agent/SKILL.md)：默认主线入口，同时提供 Codex（`agents/openai.yaml`）与 Claude Code（`agents/claude.yaml`）发现元数据。
- [testcase-bdd-sdd-skill/SKILL.md](testcase-bdd-sdd-skill/SKILL.md)：测试设计方法选择与设计态 BDD/Gherkin 协议，在整理测试设计草稿时按路由加载。

## 仓库边界

- 仓库只保存框架代码、共享 Skill、文档和框架测试；需求资料、抓包、样本、草稿、项目记录和交付结果全部放在仓库外。
- 项目内不创建 `venv`/`.venv`；Python 虚拟环境外置。
- `tests/` 只使用 `tmp_path` 动态构造临时外置目录，不存放固定业务夹具。

## 安装与常用命令

```bash
python3 -m venv /absolute/path/to/venvs/autotestmart
/absolute/path/to/venvs/autotestmart/bin/python -m pip install --upgrade pip
/absolute/path/to/venvs/autotestmart/bin/python -m pip install -e '.[documents,excel]'
```

本地开发与运行测试安装 `dev` 扩展：

```bash
/absolute/path/to/venvs/autotestmart/bin/python -m pip install -e '.[dev]'
pytest -q
```

未安装命令行脚本时，可直接从仓库运行 `python3 -m bdd_framework` 或 `python3 -m bdd_framework.qa.cli`：

```bash
qa-agent --config /path/to/qa-agent.yaml start --mode review --mode design --mode report
qa-agent --config /path/to/qa-agent.yaml visuals
qa-agent check-gherkin /path/to/design-draft.json
qa-agent --config /path/to/qa-agent.yaml record --mode design /path/to/design-draft.json
qa-agent --config /path/to/qa-agent.yaml publish
qa-agent --config /path/to/qa-agent.yaml feedback /path/to/待确认问题-req-xxx-第1版.md
qa-agent --config /path/to/qa-agent.yaml stop
```
