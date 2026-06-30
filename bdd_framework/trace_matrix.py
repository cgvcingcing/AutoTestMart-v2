"""Build Scenario-API trace matrix."""

from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from bdd_framework.openapi_index import OpenApiOperation, build_operation_index
from bdd_framework.scenario_parser import ScenarioSummary, parse_feature_dir


def build_trace_matrix(feature_dir: Path, openapi_dir: Path) -> list[dict[str, Any]]:
    """Build a trace matrix between feature scenarios and OpenAPI operations."""
    scenarios = parse_feature_dir(feature_dir)
    operations = build_operation_index(openapi_dir)
    rows: list[dict[str, Any]] = []

    for scenario in scenarios:
        matches = match_scenario_to_operations(scenario, operations)
        for operation, confidence, reason in matches:
            rows.append(
                {
                    "requirement_id": _first_tag(scenario.tags, "@REQ-"),
                    "feature_file": scenario.feature_file,
                    "scenario_name": scenario.scenario_name,
                    "scenario_tags": " ".join(scenario.tags),
                    "operation_id": operation.operation_id,
                    "method": operation.method,
                    "path": operation.path,
                    "openapi_file": operation.openapi_file,
                    "match_confidence": confidence,
                    "match_reason": reason,
                    "execution_status": "not_run",
                    "case_id": "",
                    "dataset_id": "",
                }
            )
    return rows


def match_scenario_to_operations(
    scenario: ScenarioSummary,
    operations: list[OpenApiOperation],
    limit: int = 3,
) -> list[tuple[OpenApiOperation, str, str]]:
    """Match a scenario to OpenAPI operations using auditable heuristics."""
    scored: list[tuple[float, OpenApiOperation, str]] = []
    scenario_text = scenario.searchable_text()
    for operation in operations:
        operation_text = operation.searchable_text()
        score = SequenceMatcher(None, scenario_text, operation_text).ratio()
        reasons = []

        for token in _keywords_from_text(scenario_text):
            if token in operation_text:
                score += 0.15
                reasons.append(f"关键词命中：{token}")

        for tag in scenario.tags:
            tag_text = tag.lower().lstrip("@")
            if tag_text and tag_text in operation_text:
                score += 0.1
                reasons.append(f"标签命中：{tag}")

        if operation.operation_id.lower() in scenario_text:
            score += 0.4
            reasons.append("operationId 命中")

        scored.append((score, operation, "；".join(reasons) or "文本相似度匹配"))

    scored.sort(key=lambda item: item[0], reverse=True)
    return [
        (operation, _confidence(score), reason)
        for score, operation, reason in scored[:limit]
        if score >= 0.18
    ]


def _keywords_from_text(text: str) -> set[str]:
    keyword_map = {
        "登录": {"login", "auth", "token", "passport", "member"},
        "token": {"token", "auth", "bearer"},
        "用户": {"user", "member", "account"},
        "账号": {"account", "username", "login"},
        "密码": {"password", "login"},
    }
    result: set[str] = set()
    for chinese, aliases in keyword_map.items():
        if chinese in text:
            result.update(aliases)
    return result


def _confidence(score: float) -> str:
    if score >= 0.75:
        return "high"
    if score >= 0.45:
        return "medium"
    return "low"


def _first_tag(tags: list[str], prefix: str) -> str:
    for tag in tags:
        if tag.startswith(prefix):
            return tag.lstrip("@")
    return ""

