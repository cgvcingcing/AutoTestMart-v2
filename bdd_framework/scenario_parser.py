"""Parse generated feature files into scenario summaries."""

from dataclasses import dataclass
from pathlib import Path


@dataclass
class ScenarioSummary:
    """A lightweight scenario summary for trace matching."""

    feature_file: str
    feature_name: str
    scenario_name: str
    tags: list[str]
    steps: list[str]

    def searchable_text(self) -> str:
        parts = [
            self.feature_name,
            self.scenario_name,
            " ".join(self.tags),
            " ".join(self.steps),
        ]
        return " ".join(parts).lower()


def parse_feature_file(path: Path) -> list[ScenarioSummary]:
    """Parse a Gherkin feature file with simple line-based extraction."""
    feature_name = ""
    active_tags: list[str] = []
    scenarios: list[ScenarioSummary] = []
    current: ScenarioSummary | None = None

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("@"):
            active_tags = line.split()
            continue
        if line.startswith("功能:"):
            feature_name = line.split(":", 1)[1].strip()
            continue
        if line.startswith("场景:") or line.startswith("场景大纲:"):
            if current:
                scenarios.append(current)
            scenario_name = line.split(":", 1)[1].strip()
            current = ScenarioSummary(
                feature_file=str(path),
                feature_name=feature_name,
                scenario_name=scenario_name,
                tags=active_tags,
                steps=[],
            )
            active_tags = []
            continue
        if current and line.startswith(("假如 ", "当 ", "那么 ", "并且 ", "而且 ", "但是 ")):
            current.steps.append(line)

    if current:
        scenarios.append(current)
    return scenarios


def parse_feature_dir(directory: Path) -> list[ScenarioSummary]:
    """Parse all feature files in a directory recursively."""
    scenarios: list[ScenarioSummary] = []
    for path in sorted(directory.rglob("*.feature")):
        scenarios.extend(parse_feature_file(path))
    return scenarios

