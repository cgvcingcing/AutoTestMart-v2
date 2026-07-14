"""Configurable candidate matching for reviewed Scenario Bindings."""

from __future__ import annotations

from typing import Any

from rapidfuzz import fuzz

from bdd_framework.artifact_config import matching_config
from bdd_framework.config_models import MatchingConfig
from bdd_framework.openapi_index import OpenApiOperation
from bdd_framework.scenario_parser import ScenarioSummary
from bdd_framework.workspace_config import WorkspaceConfigError


def match_scenario_to_operations(
    scenario: ScenarioSummary,
    operations: list[OpenApiOperation],
    limit: int | None = None,
    settings: dict[str, Any] | None = None,
) -> list[tuple[OpenApiOperation, str, str]]:
    """Suggest auditable candidates; this function never confirms a Binding."""
    config = _settings(settings)
    limit = limit or int(config["candidate_limit"])
    weights = config["weights"]
    scenario_text = scenario.searchable_text()
    scored: list[tuple[float, OpenApiOperation, str]] = []

    for operation in operations:
        operation_text = operation.searchable_text()
        score = (fuzz.WRatio(scenario_text, operation_text) / 100.0) * float(weights["text"])
        reasons: list[str] = []

        for token in _keywords_from_text(scenario_text, config.get("dictionaries", [])):
            if token.lower() in operation_text:
                score += float(weights["keyword"])
                reasons.append(f"关键词命中：{token}")

        for tag in scenario.tags:
            tag_text = tag.lower().lstrip("@")
            if tag_text and tag_text in operation_text:
                score += float(weights["tag"])
                reasons.append(f"标签命中：{tag}")

        if operation.operation_id.lower() in scenario_text:
            score += float(weights["operation_id"])
            reasons.append("operationId 命中")

        scored.append((score, operation, "；".join(reasons) or "RapidFuzz 文本相似度匹配"))

    scored.sort(key=lambda item: (item[0], item[1].identity.key), reverse=True)
    return [
        (operation, _confidence(score, config["confidence"]), reason)
        for score, operation, reason in scored[:limit]
        if score >= float(config["minimum_score"])
    ]


def _settings(value: dict[str, Any] | None) -> dict[str, Any]:
    if value is not None:
        return MatchingConfig.model_validate(value).model_dump(mode="python")
    try:
        return matching_config()
    except WorkspaceConfigError:
        return MatchingConfig().model_dump(mode="python")


def _keywords_from_text(text: str, dictionaries: list[dict[str, Any]]) -> set[str]:
    result: set[str] = set()
    for item in dictionaries:
        term = str(item.get("term", ""))
        aliases = {str(value) for value in item.get("aliases", []) or []}
        if term and term.lower() in text:
            result.update(aliases)
    return result


def _confidence(score: float, thresholds: dict[str, float]) -> str:
    if score >= float(thresholds["high"]):
        return "high"
    if score >= float(thresholds["medium"]):
        return "medium"
    return "low"
