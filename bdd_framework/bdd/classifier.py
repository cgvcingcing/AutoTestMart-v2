"""Classify which execution layer can observe a design-state BDD scenario."""

from __future__ import annotations

from dataclasses import dataclass
import re

from bdd_framework.config.models import ClassificationConfig
from bdd_framework.domain import ScenarioScope
from bdd_framework.bdd.parser import ScenarioSummary
from bdd_framework.config.workspace import WorkspaceConfig, load_workspace_config


API_SCOPE = ScenarioScope.API.value
API_INDIRECT_SCOPE = ScenarioScope.API_INDIRECT.value
E2E_PENDING_SCOPE = ScenarioScope.E2E_PENDING.value
UNRESOLVED_SCOPE = ScenarioScope.UNRESOLVED.value

_SCOPE_TAGS = {"@api", "@api_indirect", "@e2e_pending", "@unresolved"}
_ASCII_TOKEN_CHAR = r"A-Za-z0-9_"


@dataclass(frozen=True)
class ScopeClassification:
    """Automation scope and auditable classification reasons."""

    scope: str
    reasons: list[str]


def _contains_ui_keyword(text: str, keyword: str) -> bool:
    """Match ASCII UI keywords as tokens while preserving CJK substring matching."""
    if keyword.isascii():
        return bool(
            re.search(
                rf"(?<![{_ASCII_TOKEN_CHAR}]){re.escape(keyword)}(?![{_ASCII_TOKEN_CHAR}])",
                text,
            )
        )
    return keyword in text


def classify_scenario(
    scenario: ScenarioSummary,
    *,
    settings: ClassificationConfig | None = None,
    workspace: WorkspaceConfig | None = None,
) -> ScopeClassification:
    """Classify a scenario while preventing API success from masking UI assertions."""
    config = settings or (workspace or load_workspace_config()).model.classification
    ui_tags = {f"@{str(item).lower().lstrip('@')}" for item in config.ui_tags}
    ui_keywords = tuple(str(item).lower() for item in config.ui_keywords)
    api_keywords = tuple(str(item).lower() for item in config.api_keywords)
    normalized_tags = {tag.lower().replace("-", "_") for tag in scenario.tags}
    explicit_scopes = sorted(normalized_tags & _SCOPE_TAGS)
    text = scenario.searchable_text()
    has_ui = bool(normalized_tags & ui_tags) or any(
        _contains_ui_keyword(text, keyword) for keyword in ui_keywords
    )
    has_api = "@api" in normalized_tags or "@api_indirect" in normalized_tags or any(
        keyword in text for keyword in api_keywords
    )

    if not scenario.scenario_id:
        return ScopeClassification(UNRESOLVED_SCOPE, ["缺少稳定 scenario_id 标签"])
    if len(explicit_scopes) != 1:
        detail = "、".join(explicit_scopes) if explicit_scopes else "无"
        return ScopeClassification(UNRESOLVED_SCOPE, [f"必须且只能标记一个 Scope，当前为：{detail}"])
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
