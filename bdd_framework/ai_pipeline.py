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

## 4. 自动化约束

- BDD feature 必须使用 `docs/AI-BDD通用步骤协议.md` 中的步骤。
- OpenAPI 文档放在 `api_specs/openapi/`。
- 接口用例由 OpenAPI 自动生成或放在 `test_data/cases/`。
- 参数化数据由 OpenAPI 自动生成或放在 `test_data/datasets/`。

## 5. 验收标准

| 编号 | Given | When | Then |
| --- | --- | --- | --- |
| AC-001 | 已提供 OpenAPI 和真实环境配置 | 执行自动化测试 | 生成 Allure 与质量覆盖报告 |
"""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(content, encoding="utf-8")
    return output_path


def generate_bdd(prd_path: Path, output_path: Path) -> Path:
    """Generate a BDD draft that follows the generic step protocol."""
    content = f"""# language: zh-CN
@ai-generated @api @draft
功能: 根据范式 PRD 生成的接口自动化草稿
  为了验证 PRD 中定义的接口行为
  作为接口自动化执行者
  我希望通过通用步骤执行接口用例并输出报告

  @REQ-DRAFT-001 @scenario @positive
  场景: 执行 OpenAPI 自动生成接口用例
    当 执行接口用例 "请替换为生成的 case_id"
    那么 响应状态码应为 200
    并且 响应体应符合 OpenAPI schema
"""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(content, encoding="utf-8")
    return output_path
