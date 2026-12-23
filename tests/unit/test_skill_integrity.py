from __future__ import annotations

import re
import tomllib
from pathlib import Path

import yaml
from gherkin.parser import Parser

from bdd_framework import __version__

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
QA_SKILL_ROOT = REPOSITORY_ROOT / "qa-agent"
DESIGN_SKILL_ROOT = REPOSITORY_ROOT / "testcase-bdd-sdd-skill"
AGENTS_PATH = REPOSITORY_ROOT / "AGENTS.md"
CLAUDE_MD_PATH = REPOSITORY_ROOT / "CLAUDE.md"
README_PATH = REPOSITORY_ROOT / "README.md"
SCOPE_TAGS = ("@api", "@api-indirect", "@e2e-pending", "@unresolved")


def test_qa_agent_skill_has_discovery_metadata_for_codex_and_claude():
    skill_content = (QA_SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
    frontmatter = yaml.safe_load(skill_content.split("---", 2)[1])
    assert frontmatter["name"] == "qa-agent"
    assert "autotestmart-ai-orchestrator" not in skill_content

    for filename in ("agents/openai.yaml", "agents/claude.yaml"):
        metadata = yaml.safe_load((QA_SKILL_ROOT / filename).read_text(encoding="utf-8"))
        assert metadata["policy"]["allow_implicit_invocation"] is True
        assert "$qa-agent" in metadata["interface"]["default_prompt"]


def test_testcase_skill_machine_contract_and_metadata_are_stable():
    skill_path = DESIGN_SKILL_ROOT / "SKILL.md"
    content = skill_path.read_text(encoding="utf-8")
    frontmatter = yaml.safe_load(content.split("---", 2)[1])

    assert frontmatter["name"] == "testcase-bdd-sdd"
    assert (DESIGN_SKILL_ROOT / "assets/output-template.md").is_file()
    assert (DESIGN_SKILL_ROOT / "references/method-selection.md").is_file()
    assert (DESIGN_SKILL_ROOT / "references/bdd-gherkin.md").is_file()

    combined = "\n".join(path.read_text(encoding="utf-8") for path in DESIGN_SKILL_ROOT.rglob("*.md"))
    for scope_tag in SCOPE_TAGS:
        assert re.search(rf"{re.escape(scope_tag)}(?![A-Za-z0-9_-])", combined)

    for filename in ("agents/openai.yaml", "agents/claude.yaml"):
        metadata = yaml.safe_load((DESIGN_SKILL_ROOT / filename).read_text(encoding="utf-8"))
        assert metadata["policy"]["allow_implicit_invocation"] is True
        assert "$testcase-bdd-sdd" in metadata["interface"]["default_prompt"]


def test_frozen_v2_orchestrator_skill_is_removed():
    assert not (REPOSITORY_ROOT / "autotestmart-ai-orchestrator").exists()


def test_project_instructions_route_through_qa_agent_and_design_skill():
    for path, heading in (
        (AGENTS_PATH, "AutoTestMart Codex 项目指令"),
        (CLAUDE_MD_PATH, "AutoTestMart Claude Code 项目指令"),
    ):
        content = path.read_text(encoding="utf-8")
        assert heading in content
        assert "与工具或模型交互时使用英语，与用户交互时使用中文" in content
        assert "qa-agent/SKILL.md" in content
        assert "testcase-bdd-sdd-skill/SKILL.md" in content
        assert "autotestmart-ai-orchestrator" not in content
        assert "G0` 至 `G9" not in content


def test_all_skill_gherkin_examples_are_parseable():
    examples: list[tuple[Path, str]] = []
    pattern = re.compile(r"```gherkin\s*\n(.*?)```", re.DOTALL)
    for path in DESIGN_SKILL_ROOT.rglob("*.md"):
        examples.extend((path, match.group(1)) for match in pattern.finditer(path.read_text(encoding="utf-8")))

    assert examples
    for path, source in examples:
        try:
            Parser().parse(source)
        except Exception as error:  # pragma: no cover - assertion adds the source path
            raise AssertionError(f"Skill Gherkin 示例无法解析：{path.relative_to(REPOSITORY_ROOT)}") from error


def test_readme_exposes_qa_agent_and_design_skill_entrypoints():
    readme = README_PATH.read_text(encoding="utf-8")

    assert "qa-agent/SKILL.md" in readme
    assert "testcase-bdd-sdd-skill/SKILL.md" in readme
    assert "1362bef" in readme
    assert "qa-agent --config" in readme
    assert "autotestmart --config" not in readme


def test_package_version_and_agents_claude_instruction_parity():
    pyproject = tomllib.loads((REPOSITORY_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["version"] == __version__

    agents_norm = AGENTS_PATH.read_text(encoding="utf-8").replace("Codex", "Agent")
    claude_norm = CLAUDE_MD_PATH.read_text(encoding="utf-8").replace("Claude Code", "Agent")
    assert agents_norm == claude_norm, "AGENTS.md 与 CLAUDE.md 内容发生漂移，请保持同步"
