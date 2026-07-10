"""Pluggable AI artifact generation pipeline.

The default implementation is deterministic and template-based so the project
can run without external model credentials. A future model provider can replace
these functions while keeping the same file contracts.
"""

from pathlib import Path


def generate_clarification(raw_path: Path, output_path: Path) -> Path:
    """Generate clarification questions from a raw requirement document."""
    raw_text = raw_path.read_text(encoding="utf-8")
    content = f"""# 待澄清需求点

## 输入材料

`{raw_path}`

## 自动识别摘要

{raw_text[:1000]}

## 待澄清问题

- 业务目标是否明确？
- 目标用户和触发场景是什么？
- 涉及哪些 OpenAPI 接口？
- 有哪些必填字段、边界值和异常规则？
- 测试数据来源是数据库、本地固定数据还是接口返回？
- 鉴权方式、base_url、测试账号是否已提供？
- 哪些场景必须真实执行，是否有依赖前置数据？
"""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(content, encoding="utf-8")
    return output_path


def generate_prd(raw_path: Path, clarification_path: Path, output_path: Path) -> Path:
    """Generate a normalized PRD draft from raw requirements and clarifications."""
    raw_text = raw_path.read_text(encoding="utf-8")
    clarification = clarification_path.read_text(encoding="utf-8") if clarification_path.exists() else ""
    content = f"""# 范式 PRD 草稿

## 1. 输入来源

- 原始需求：`{raw_path}`
- 澄清问题：`{clarification_path}`

## 2. 背景与目标

{raw_text[:800]}

## 3. 待确认项

{clarification[:800]}

## 4. 测试设计与自动化约束

- 测试用例 Skill 输出设计态业务 Gherkin，不直接引用 case_id、dataset_id 或通用执行步骤。
- 每个场景必须有稳定 `@SCN-...` 标签，并按 `@api`、`@api-indirect`、`@e2e-pending`、`@unresolved` 标注可观测范围。
- OpenAPI、环境配置和数据源均由外置工作区配置提供。
- 设计态场景需经过人工确认 Binding 后，才能编译为接口自动化执行 Feature。

## 5. 验收标准

| 编号 | Given | When | Then |
| --- | --- | --- | --- |
| AC-001 | 已提供 OpenAPI 和真实环境配置 | 执行自动化测试 | 生成 Allure 与质量覆盖报告 |
"""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(content, encoding="utf-8")
    return output_path


def generate_bdd(prd_path: Path, output_path: Path) -> Path:
    """Generate a design-state BDD scaffold, not an executable API Feature."""
    content = f"""# language: zh-CN
@ai-generated @design-bdd @unresolved
功能: 根据范式 PRD 生成的业务测试设计草稿
  为了验证 PRD 中定义的业务行为
  作为业务测试设计者
  我希望先描述业务前置、动作和可观测结果，再建立接口 Binding

  @SCN-DRAFT-001 @REQ-DRAFT-001 @unresolved @scenario
  场景: 待测试用例 Skill 根据范式 PRD 细化的业务行为
    假如 已确认业务前置条件
    当 业务参与者执行目标动作
    那么 系统应产生可观察且待确认的业务结果
"""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(content, encoding="utf-8")
    return output_path
