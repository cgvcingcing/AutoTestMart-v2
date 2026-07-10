"""Parse design-state Gherkin feature files into auditable scenario summaries."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import re


_STEP_PREFIXES = ("假如 ", "当 ", "那么 ", "并且 ", "而且 ", "但是 ", "Given ", "When ", "Then ", "And ", "But ")
_SCENARIO_ID_PATTERNS = (
    re.compile(r"^@(SCN-[A-Za-z0-9_.-]+)$", re.IGNORECASE),
    re.compile(r"^@(SCENARIO-[A-Za-z0-9_.-]+)$", re.IGNORECASE),
    re.compile(r"^@(SID-[A-Za-z0-9_.-]+)$", re.IGNORECASE),
    re.compile(r"^@scenario[_-]id[:=]([A-Za-z0-9_.-]+)$", re.IGNORECASE),
)


@dataclass
class ScenarioSummary:
    """A design-state scenario summary used for classification and trace matching."""

    feature_file: str
    feature_name: str
    scenario_name: str
    tags: list[str]
    steps: list[str]
    scenario_id: str = ""
    requirement_ids: list[str] = field(default_factory=list)
    scenario_kind: str = "scenario"
    examples: list[dict[str, str]] = field(default_factory=list)

    def searchable_text(self) -> str:
        parts = [
            self.feature_name,
            self.scenario_name,
            " ".join(self.tags),
            " ".join(self.steps),
        ]
        return " ".join(parts).lower()


def parse_feature_file(path: Path) -> list[ScenarioSummary]:
    """Parse one Chinese or English Gherkin file without requiring executable steps."""
    lines = path.read_text(encoding="utf-8").splitlines()
    feature_name = ""
    feature_tags: list[str] = []
    pending_tags: list[str] = []
    scenarios: list[ScenarioSummary] = []
    current: ScenarioSummary | None = None
    examples_header: list[str] | None = None

    for raw_line in lines:
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("@"):
            pending_tags.extend(line.split())
            examples_header = None
            continue
        if line.startswith(("功能:", "Feature:")):
            feature_name = line.split(":", 1)[1].strip()
            feature_tags = _deduplicate(pending_tags)
            pending_tags = []
            continue
        if line.startswith(("场景:", "场景大纲:", "Scenario:", "Scenario Outline:")):
            if current:
                scenarios.append(current)
            scenario_name = line.split(":", 1)[1].strip()
            tags = _deduplicate([*feature_tags, *pending_tags])
            current = ScenarioSummary(
                feature_file=str(path),
                feature_name=feature_name,
                scenario_name=scenario_name,
                tags=tags,
                steps=[],
                scenario_id=_extract_scenario_id(tags),
                requirement_ids=_extract_requirement_ids(tags),
                scenario_kind="outline" if "大纲" in line or "Outline" in line else "scenario",
            )
            pending_tags = []
            examples_header = None
            continue
        if current and line.startswith(_STEP_PREFIXES):
            current.steps.append(line)
            examples_header = None
            continue
        if current and line.startswith(("例子:", "Examples:")):
            examples_header = []
            continue
        if current and examples_header is not None and _is_table_row(line):
            cells = _parse_table_row(line)
            if not examples_header:
                examples_header = cells
            else:
                current.examples.append(
                    {
                        name: cells[index] if index < len(cells) else ""
                        for index, name in enumerate(examples_header)
                    }
                )

    if current:
        scenarios.append(current)
    return scenarios


def parse_feature_dir(directory: Path) -> list[ScenarioSummary]:
    """Parse all design feature files in a directory recursively."""
    if not directory.exists():
        return []
    scenarios: list[ScenarioSummary] = []
    for path in sorted(directory.rglob("*.feature")):
        scenarios.extend(parse_feature_file(path))
    return scenarios


def _extract_scenario_id(tags: list[str]) -> str:
    for tag in tags:
        for pattern in _SCENARIO_ID_PATTERNS:
            match = pattern.match(tag)
            if match:
                return match.group(1)
    return ""


def _extract_requirement_ids(tags: list[str]) -> list[str]:
    return [tag.lstrip("@") for tag in tags if tag.upper().startswith("@REQ-")]


def _deduplicate(values: list[str]) -> list[str]:
    return list(dict.fromkeys(values))


def _is_table_row(line: str) -> bool:
    return line.startswith("|") and line.endswith("|")


def _parse_table_row(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip("|").split("|")]
