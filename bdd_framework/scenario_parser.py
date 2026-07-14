"""Parse design-state Gherkin with Cucumber's official parser and AST."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import re
from typing import Any, Iterable

from gherkin.parser import Parser


_SCENARIO_ID_PATTERNS = (
    re.compile(r"^@(SCN-[A-Za-z0-9_.-]+)$", re.IGNORECASE),
    re.compile(r"^@(SCENARIO-[A-Za-z0-9_.-]+)$", re.IGNORECASE),
    re.compile(r"^@(SID-[A-Za-z0-9_.-]+)$", re.IGNORECASE),
    re.compile(r"^@scenario[_-]id[:=]([A-Za-z0-9_.-]+)$", re.IGNORECASE),
)


class GherkinParseError(ValueError):
    """Raised when an external Feature cannot be parsed by official Gherkin."""


@dataclass(frozen=True)
class ScenarioSummary:
    """A normalized scenario summary derived from the official Gherkin AST."""

    feature_file: str
    feature_name: str
    scenario_name: str
    tags: list[str]
    steps: list[str]
    scenario_id: str = ""
    requirement_ids: list[str] = field(default_factory=list)
    scenario_kind: str = "scenario"
    examples: list[dict[str, str]] = field(default_factory=list)
    rule_name: str = ""
    background_steps: list[str] = field(default_factory=list)
    language: str = "en"

    def searchable_text(self) -> str:
        parts = [
            self.feature_name,
            self.rule_name,
            self.scenario_name,
            " ".join(self.tags),
            " ".join(self.background_steps),
            " ".join(self.steps),
        ]
        return " ".join(parts).lower()


def parse_feature_file(path: Path) -> list[ScenarioSummary]:
    """Parse one Feature using Cucumber Gherkin, including rules and backgrounds."""
    try:
        document = Parser().parse(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise GherkinParseError(f"Gherkin 解析失败：{path}: {exc}") from exc
    feature = document.get("feature")
    if not isinstance(feature, dict):
        return []

    feature_tags = _tag_names(feature.get("tags", []))
    feature_background: list[str] = []
    summaries: list[ScenarioSummary] = []
    children = feature.get("children", []) or []
    for child in children:
        if "background" in child:
            feature_background = _steps(child["background"].get("steps", []))
            continue
        if "scenario" in child:
            summaries.append(
                _scenario_summary(
                    path,
                    feature,
                    child["scenario"],
                    feature_tags,
                    feature_background,
                )
            )
            continue
        if "rule" in child:
            summaries.extend(
                _rule_summaries(path, feature, child["rule"], feature_tags, feature_background)
            )
    return summaries


def parse_feature_dir(directory: Path) -> list[ScenarioSummary]:
    """Parse all external design Feature files recursively."""
    if not directory.exists():
        return []
    scenarios: list[ScenarioSummary] = []
    for path in sorted(directory.rglob("*.feature")):
        scenarios.extend(parse_feature_file(path))
    return scenarios


def _rule_summaries(
    path: Path,
    feature: dict[str, Any],
    rule: dict[str, Any],
    feature_tags: list[str],
    feature_background: list[str],
) -> list[ScenarioSummary]:
    rule_tags = _deduplicate([*feature_tags, *_tag_names(rule.get("tags", []))])
    background_steps = list(feature_background)
    summaries: list[ScenarioSummary] = []
    for child in rule.get("children", []) or []:
        if "background" in child:
            background_steps = [*feature_background, *_steps(child["background"].get("steps", []))]
        elif "scenario" in child:
            summaries.append(
                _scenario_summary(
                    path,
                    feature,
                    child["scenario"],
                    rule_tags,
                    background_steps,
                    rule_name=str(rule.get("name", "")),
                )
            )
    return summaries


def _scenario_summary(
    path: Path,
    feature: dict[str, Any],
    scenario: dict[str, Any],
    inherited_tags: list[str],
    background_steps: list[str],
    rule_name: str = "",
) -> ScenarioSummary:
    tags = _deduplicate([*inherited_tags, *_tag_names(scenario.get("tags", []))])
    keyword = str(scenario.get("keyword", ""))
    kind = "outline" if scenario.get("examples") or "Outline" in keyword or "大纲" in keyword else "scenario"
    return ScenarioSummary(
        feature_file=str(path.resolve()),
        feature_name=str(feature.get("name", "")),
        scenario_name=str(scenario.get("name", "")),
        tags=tags,
        steps=_steps(scenario.get("steps", [])),
        scenario_id=_extract_scenario_id(tags),
        requirement_ids=_extract_requirement_ids(tags),
        scenario_kind=kind,
        examples=_examples(scenario.get("examples", [])),
        rule_name=rule_name,
        background_steps=list(background_steps),
        language=str(feature.get("language", "en")),
    )


def _steps(values: Iterable[dict[str, Any]]) -> list[str]:
    result: list[str] = []
    for step in values:
        text = f"{str(step.get('keyword', '')).strip()} {str(step.get('text', '')).strip()}".strip()
        argument = step.get("dataTable") or step.get("docString")
        if isinstance(argument, dict):
            if "content" in argument:
                text += f"\n{argument['content']}"
            elif "rows" in argument:
                rows = [
                    " | ".join(str(cell.get("value", "")) for cell in row.get("cells", []))
                    for row in argument.get("rows", [])
                ]
                if rows:
                    text += "\n" + "\n".join(rows)
        result.append(text)
    return result


def _examples(values: Iterable[dict[str, Any]]) -> list[dict[str, str]]:
    result: list[dict[str, str]] = []
    for block in values:
        header = block.get("tableHeader") or {}
        names = [str(cell.get("value", "")) for cell in header.get("cells", [])]
        for row in block.get("tableBody", []) or []:
            cells = [str(cell.get("value", "")) for cell in row.get("cells", [])]
            result.append({name: cells[index] if index < len(cells) else "" for index, name in enumerate(names)})
    return result


def _tag_names(values: Iterable[dict[str, Any]]) -> list[str]:
    return [str(item.get("name", "")) for item in values if item.get("name")]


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
