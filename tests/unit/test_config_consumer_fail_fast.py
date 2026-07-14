from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from bdd_framework.bdd.classifier import classify_scenario
from bdd_framework.bdd.parser import parse_feature_file
from bdd_framework.config.redaction import redact_data
from bdd_framework.config.workspace import WorkspaceConfigError


def _write_config_value(config_path: Path, path: tuple[str, ...], value: object) -> None:
    document = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    current = document
    for key in path[:-1]:
        current = current.setdefault(key, {})
    current[path[-1]] = value
    config_path.write_text(
        yaml.safe_dump(document, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )


def _scenario(roots: dict[str, Path]):
    feature = roots["bdd_design"] / "config-consumer.feature"
    feature.write_text(
        """# language: zh-CN
功能: 配置消费者
  @SCN-CONFIG-001
  场景: 校验配置
    当 执行配置消费者
""",
        encoding="utf-8",
    )
    return parse_feature_file(feature)[0]


def test_classifier_rejects_invalid_external_config_without_default_fallback(workspace_factory):
    roots = workspace_factory()
    _write_config_value(roots["config"], ("classification", "ui_tags"), {"invalid": True})

    with pytest.raises(WorkspaceConfigError, match="classification.ui_tags"):
        classify_scenario(_scenario(roots))


def test_matcher_rejects_invalid_external_config_without_default_fallback(workspace_factory):
    from bdd_framework.bdd.matcher import match_scenario_to_operations

    roots = workspace_factory()
    _write_config_value(roots["config"], ("matching", "candidate_limit"), 0)

    with pytest.raises(WorkspaceConfigError, match="matching.candidate_limit"):
        match_scenario_to_operations(_scenario(roots), [])


def test_redaction_rejects_invalid_external_config_without_default_fallback(workspace_factory):
    roots = workspace_factory()
    _write_config_value(roots["config"], ("security", "redaction", "max_text_length"), 0)

    with pytest.raises(WorkspaceConfigError, match="security.redaction.max_text_length"):
        redact_data({"token": "secret"})
