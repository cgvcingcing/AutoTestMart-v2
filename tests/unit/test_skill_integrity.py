from __future__ import annotations

import re
from pathlib import Path

import yaml
from gherkin.parser import Parser


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
SKILL_ROOT = REPOSITORY_ROOT / "testcase-bdd-sdd-skill"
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
