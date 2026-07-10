"""Classify which execution layer can observe a design-state BDD scenario."""

from __future__ import annotations

from dataclasses import dataclass

from bdd_framework.scenario_parser import ScenarioSummary


API_SCOPE = "api"
API_INDIRECT_SCOPE = "api_indirect"
E2E_PENDING_SCOPE = "e2e_pending"
UNRESOLVED_SCOPE = "unresolved"

_UI_TAGS = {"@ui", "@frontend", "@e2e", "@web", "@mobile"}
_UI_KEYWORDS = ("前端", "页面", "展示", "按钮", "卡片", "布局", "文案", "ui", "浏览器", "点击", "打开")
_API_KEYWORDS = ("接口", "响应", "返回", "状态码", "字段", "jsonpath", "schema", "http", "operationid")


@dataclass(frozen=True)
class ScopeClassification:
    """Automation scope and auditable classification reasons."""

    scope: str
    reasons: list[str]


def classify_scenario(scenario: ScenarioSummary) -> ScopeClassification:
    """Classify a scenario while preventing API success from masking UI assertions."""
    normalized_tags = {tag.lower().replace("-", "_") for tag in scenario.tags}
    text = scenario.searchable_text()
    has_ui = bool(normalized_tags & _UI_TAGS) or any(keyword in text for keyword in _UI_KEYWORDS)
    has_api = "@api" in normalized_tags or "@api_indirect" in normalized_tags or any(
        keyword in text for keyword in _API_KEYWORDS
    )

    if not scenario.scenario_id:
        return ScopeClassification(UNRESOLVED_SCOPE, ["缺少稳定 scenario_id 标签"])
    if "@unresolved" in normalized_tags:
        return ScopeClassification(UNRESOLVED_SCOPE, ["场景显式标记为 unresolved"])
    if "@e2e_pending" in normalized_tags:
        return ScopeClassification(E2E_PENDING_SCOPE, ["场景显式标记为 e2e_pending"])
    if has_ui and has_api:
        return ScopeClassification(
            UNRESOLVED_SCOPE,
            ["同一场景同时包含接口与 UI 可观测点，需拆分后分别归类"],
        )
    if "@api_indirect" in normalized_tags:
        return ScopeClassification(API_INDIRECT_SCOPE, ["场景显式标记为 api-indirect"])
    if "@api" in normalized_tags:
        return ScopeClassification(API_SCOPE, ["场景显式标记为 api"])
    if has_ui:
        return ScopeClassification(E2E_PENDING_SCOPE, ["仅检测到 UI 可观测点，当前阶段保留为 E2E 待接入"])
    if has_api:
        return ScopeClassification(API_SCOPE, ["根据接口响应/字段/状态码语义识别为 API 场景"])
    return ScopeClassification(UNRESOLVED_SCOPE, ["未识别到明确的 API 或 UI 可观测点"])
