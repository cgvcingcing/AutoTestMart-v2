from __future__ import annotations

import re
from pathlib import Path

import yaml
from gherkin.parser import Parser


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
SKILL_ROOT = REPOSITORY_ROOT / "testcase-bdd-sdd-skill"
ORCHESTRATOR_ROOT = REPOSITORY_ROOT / "autotestmart-ai-orchestrator"
AGENTS_PATH = REPOSITORY_ROOT / "AGENTS.md"
CLAUDE_MD_PATH = REPOSITORY_ROOT / "CLAUDE.md"
SCOPE_TAGS = ("@api", "@api-indirect", "@e2e-pending", "@unresolved")


def test_skill_machine_contract_and_references_are_stable():
    skill_path = SKILL_ROOT / "SKILL.md"
    content = skill_path.read_text(encoding="utf-8")
    frontmatter = yaml.safe_load(content.split("---", 2)[1])

    assert frontmatter["name"] == "testcase-bdd-sdd"
    assert (SKILL_ROOT / "assets/output-template.md").is_file()
    assert (SKILL_ROOT / "references/method-selection.md").is_file()
    assert (SKILL_ROOT / "references/bdd-gherkin.md").is_file()

    combined = "\n".join(path.read_text(encoding="utf-8") for path in SKILL_ROOT.rglob("*.md"))
    for scope_tag in SCOPE_TAGS:
        assert scope_tag in combined


def test_codex_orchestrator_skill_has_discovery_metadata_and_complete_gate_protocol():
    skill_content = (ORCHESTRATOR_ROOT / "SKILL.md").read_text(encoding="utf-8")
    frontmatter = yaml.safe_load(skill_content.split("---", 2)[1])
    metadata = yaml.safe_load(
        (ORCHESTRATOR_ROOT / "agents/openai.yaml").read_text(encoding="utf-8")
    )

    assert frontmatter["name"] == "autotestmart-ai-orchestrator"
    assert metadata["policy"]["allow_implicit_invocation"] is True
    assert "$autotestmart-ai-orchestrator" in metadata["interface"]["default_prompt"]
    assert (ORCHESTRATOR_ROOT / "references/workflow.md").is_file()
    gate_protocol = (ORCHESTRATOR_ROOT / "references/gates.md").read_text(encoding="utf-8")
    for gate_id in (f"G{index}" for index in range(10)):
        assert gate_id in gate_protocol


def test_testcase_skill_has_codex_discovery_metadata():
    metadata = yaml.safe_load((SKILL_ROOT / "agents/openai.yaml").read_text(encoding="utf-8"))

    assert metadata["policy"]["allow_implicit_invocation"] is True
    assert "$testcase-bdd-sdd" in metadata["interface"]["default_prompt"]


def test_project_agents_instructions_route_codex_through_chinese_skill_protocol():
    content = AGENTS_PATH.read_text(encoding="utf-8")

    assert "AutoTestMart Codex 项目指令" in content
    assert "与工具或模型交互时使用英语，与用户交互时使用中文" in content
    assert "autotestmart-ai-orchestrator/SKILL.md" in content
    assert "testcase-bdd-sdd-skill/SKILL.md" in content
    assert "$autotestmart-ai-orchestrator" in content
    assert "$testcase-bdd-sdd" in content
    assert "`G0` 至 `G9`" in content
    assert "allow_implicit_invocation" not in content


def test_claude_orchestrator_skill_has_discovery_metadata_and_complete_gate_protocol():
    skill_content = (ORCHESTRATOR_ROOT / "SKILL.md").read_text(encoding="utf-8")
    frontmatter = yaml.safe_load(skill_content.split("---", 2)[1])
    metadata = yaml.safe_load(
        (ORCHESTRATOR_ROOT / "agents/claude.yaml").read_text(encoding="utf-8")
    )

    assert frontmatter["name"] == "autotestmart-ai-orchestrator"
    assert metadata["policy"]["allow_implicit_invocation"] is True
    assert "$autotestmart-ai-orchestrator" in metadata["interface"]["default_prompt"]
    assert (ORCHESTRATOR_ROOT / "references/workflow.md").is_file()
    gate_protocol = (ORCHESTRATOR_ROOT / "references/gates.md").read_text(encoding="utf-8")
    for gate_id in (f"G{index}" for index in range(10)):
        assert gate_id in gate_protocol


def test_testcase_skill_has_claude_discovery_metadata():
    metadata = yaml.safe_load((SKILL_ROOT / "agents/claude.yaml").read_text(encoding="utf-8"))

    assert metadata["policy"]["allow_implicit_invocation"] is True
    assert "$testcase-bdd-sdd" in metadata["interface"]["default_prompt"]


def test_project_claude_instructions_route_claude_through_chinese_skill_protocol():
    content = CLAUDE_MD_PATH.read_text(encoding="utf-8")

    assert "AutoTestMart Claude Code 项目指令" in content
    assert "与工具或模型交互时使用英语，与用户交互时使用中文" in content
    assert "autotestmart-ai-orchestrator/SKILL.md" in content
    assert "testcase-bdd-sdd-skill/SKILL.md" in content
    assert "$autotestmart-ai-orchestrator" in content
    assert "$testcase-bdd-sdd" in content
    assert "`G0` 至 `G9`" in content
    assert "allow_implicit_invocation" not in content


def test_all_skill_gherkin_examples_are_parseable():
    examples: list[tuple[Path, str]] = []
    pattern = re.compile(r"```gherkin\s*\n(.*?)```", re.DOTALL)
    for path in SKILL_ROOT.rglob("*.md"):
        examples.extend((path, match.group(1)) for match in pattern.finditer(path.read_text(encoding="utf-8")))

    assert examples
    for path, source in examples:
        try:
            Parser().parse(source)
        except Exception as error:  # pragma: no cover - assertion adds the source path
            raise AssertionError(f"Skill Gherkin 示例无法解析：{path.relative_to(REPOSITORY_ROOT)}") from error


def test_readme_exposes_skill_as_the_design_entrypoint():
    readme = (REPOSITORY_ROOT / "README.md").read_text(encoding="utf-8")

    assert "testcase-bdd-sdd-skill/SKILL.md" in readme
    assert "设计态 Gherkin" in readme


def test_configuration_and_progress_documentation_match_runtime_entrypoints():
    readme = (REPOSITORY_ROOT / "README.md").read_text(encoding="utf-8")
    minimum_section = readme.split("正式闭环配置必须声明", 1)[1].split("```", 2)[1]
    progress = (
        REPOSITORY_ROOT / "docs/AI-BDD项目进度与任务管控表.md"
    ).read_text(encoding="utf-8")
    runbook = (REPOSITORY_ROOT / "docs/AI-BDD运行手册.md").read_text(encoding="utf-8")

    assert "workspace:" in minimum_section
    assert "project_name:" in minimum_section
    assert "requirement_name:" in minimum_section
    assert "inputs:" in minimum_section
    assert "openapi:" in minimum_section
    assert "environment:" in minimum_section
    assert "name:" in minimum_section
    assert "kind: test" in minimum_section
    assert "base_url:" in minimum_section
    assert "preflight/init/refresh/prepare/approve/approve-execution/pipeline/failure-note/status" in progress
    assert "ai preflight --json-output" in readme
    assert "ai init --reviewer" in readme
    assert "ai approve-execution" in readme
    assert "ai pipeline` 一个入口" in readme
    for obsolete in (
        '$ATM --config "$CFG" run',
        '$ATM --config "$CFG" contract',
        '$ATM --config "$CFG" pipeline',
        "Schemathesis",
    ):
        assert obsolete not in readme
    assert "证据缺失或被修改会使 G9 转为 blocked" in readme
    assert "G9 blocked 时返回非零退出码" in runbook
